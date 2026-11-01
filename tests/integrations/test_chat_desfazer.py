"""Chat: "desfazer" volta a foto da semana, não uma semana recriada pelo modelo.

Em 01/11/2026 o atleta pediu "desfazer essa última ação" e o modelo, sem uma
ferramenta para isso, chamou adicionar_treino sete vezes reconstruindo a semana
de memória — e inventou 4h de Z2 no domingo de folga.
"""
from types import SimpleNamespace

import pytest

import app.services.chat_service as chat
import app.services.garmin_workout_service as gws

UID = "user-chat-desfazer"
SEG = "2026-11-02"
SEX, SAB, DOM = "2026-11-06", "2026-11-07", "2026-11-08"


@pytest.fixture
def _spy_deletar(monkeypatch):
    chamados = []

    async def _fake(user_id, gid):
        chamados.append(gid)
        return True

    monkeypatch.setattr(gws, "deletar_workout_garmin", _fake)
    return chamados


async def _semana_boa(fake_db):
    await fake_db.semanas.insert_one({
        "semana_inicio": SEG, "user_id": UID, "objetivo": "", "atualizado_em": "v0",
        "treinos": [
            {"data": SEX, "tipo": "FORCA", "duracao_min": 105, "descricao": "Big gear"},
            {"data": SAB, "tipo": "Z2_LONGO", "duracao_min": 240, "descricao": "Longão"},
            {"data": DOM, "tipo": "DESCANSO", "duracao_min": None, "descricao": None},
        ],
    })


async def _dias(fake_db):
    doc = await fake_db.semanas.find_one({"semana_inicio": SEG, "user_id": UID})
    return {t["data"]: t for t in doc["treinos"]}


def _chamada(i, nome, args):
    return SimpleNamespace(type="tool_use", id=f"t{i}", name=nome, input=args)


class _ClienteFalso:
    """Roteiro de respostas do modelo: cada item é uma volta do loop do chat."""

    def __init__(self, roteiro):
        self.roteiro = list(roteiro)
        self.messages = self

    async def create(self, **_):
        blocos = self.roteiro.pop(0)
        if isinstance(blocos, str):
            return SimpleNamespace(stop_reason="end_turn",
                                   content=[SimpleNamespace(type="text", text=blocos)])
        return SimpleNamespace(stop_reason="tool_use", content=blocos)


@pytest.fixture
def modelo(monkeypatch):
    async def _sem_custo(*a, **k):
        return None

    monkeypatch.setattr(chat.custo_ia_service, "registrar", _sem_custo)

    def _usar(roteiro):
        monkeypatch.setattr(chat, "_client", _ClienteFalso(roteiro))

    return _usar


class TestFerramentaDesfazer:
    def test_existe_e_o_cache_continua_no_fim_da_lista(self):
        nomes = [t["name"] for t in chat._TOOLS]
        assert "desfazer_alteracao" in nomes
        assert "cache_control" in chat._TOOLS[-1]

    async def test_o_sistema_manda_usar_a_ferramenta(self, fake_db):
        sistema = await chat._build_sistema("sem-usuario")
        assert "desfazer_alteracao, nunca adicionar_treino" in sistema

    async def test_volta_a_semana_e_mostra_como_ficou(self, fake_db, _spy_deletar):
        await _semana_boa(fake_db)
        await chat._executar_ferramenta(UID, "adicionar_treino", {
            "data": SEX, "tipo": "Z2_LONGO", "duracao_min": 105, "descricao": "Z2"})

        msg = await chat._executar_ferramenta(UID, "desfazer_alteracao", {"semana_inicio": SEG})

        assert (await _dias(fake_db))[SEX]["tipo"] == "FORCA"
        assert "FORCA" in msg
        assert not msg.startswith("Erro")

    async def test_cancela_no_garmin_o_que_deixou_de_valer(self, fake_db, _spy_deletar):
        await _semana_boa(fake_db)
        await chat._executar_ferramenta(UID, "adicionar_treino", {
            "data": DOM, "tipo": "Z2_LONGO", "duracao_min": 240, "descricao": "Z2"})
        await fake_db.semanas.update_one(
            {"semana_inicio": SEG, "user_id": UID, "treinos.data": DOM},
            {"$set": {"treinos.$.garmin_workout_id": "gid-domingo"}})

        await chat._executar_ferramenta(UID, "desfazer_alteracao", {})

        assert _spy_deletar == ["gid-domingo"]
        assert (await _dias(fake_db))[DOM]["tipo"] == "DESCANSO"

    async def test_sem_nada_para_desfazer_vira_erro_legivel(self, fake_db, _spy_deletar):
        msg = await chat._executar_ferramenta(UID, "desfazer_alteracao", {})
        assert msg.startswith("Erro:")


class TestUmaMensagemUmaAlteracao:
    async def test_desfazer_volta_a_mensagem_inteira(self, fake_db, _spy_deletar, modelo):
        """A mensagem que reescreveu a semana em várias chamadas volta de uma vez."""
        await _semana_boa(fake_db)
        modelo([
            [_chamada(1, "adicionar_treino", {"data": SEX, "tipo": "Z2_LONGO",
                                              "duracao_min": 105, "descricao": "Z2"})],
            [_chamada(2, "adicionar_treino", {"data": DOM, "tipo": "Z2_LONGO",
                                              "duracao_min": 240, "descricao": "Z2"}),
             _chamada(3, "ajustar_treino", {"data": SAB, "duracao_min": 200})],
            "Pronto.",
        ])
        await chat.responder(UID, "muda a semana")

        assert await fake_db.semanas_versoes.count_documents({}) == 1

        modelo([[_chamada(4, "desfazer_alteracao", {})], "Voltei."])
        await chat.responder(UID, "desfazer essa última ação")

        dias = await _dias(fake_db)
        assert dias[SEX]["tipo"] == "FORCA"
        assert dias[SAB]["duracao_min"] == 240
        assert dias[DOM]["tipo"] == "DESCANSO"
