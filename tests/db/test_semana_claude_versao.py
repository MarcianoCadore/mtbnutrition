"""`/semana` não grava por cima de uma semana que mudou depois do `prompt`.

Em 01/11/2026 o `salvar` levou 10 minutos entre ler o prompt e gravar; nesse
meio-tempo o atleta pôs Força na sexta e tirou o domingo pelo chat. O plano do
terminal apagou os dois ajustes sem aviso, e ele achou que o chat tinha
estragado a semana.
"""
from types import SimpleNamespace

import pytest

import app.services.plano_semana_service as pss
from app.services import semana_versao_service as sv
from app.services import treino_semana_service as tss
from scripts import semana_claude as sc

UID = "user-semana-claude"
BASE = "2026-10-26"
SEG = "2026-11-02"
SEX = "2026-11-06"

_PLANO = {
    "semana_proxima": SEG,
    "analise_semana": "ok",
    "progressao": "nova semana",
    "treinos": [{"data": SEX, "tipo": "Z2_LONGO", "duracao_min": 90, "descricao": "Z2"}],
}


@pytest.fixture
def sem_contexto(monkeypatch, tmp_path):
    """Isola o salvar das regras do plano (testadas em test_semana_claude_code)."""
    async def _ctx(user_id, semana):
        return {"proxima": SEG, "parecer": None, "sistema": "S", "prompt": "P"}

    async def _atleta(user_id):
        return {"nome": "Atleta"}

    monkeypatch.setattr(sc, "_contexto", _ctx)
    monkeypatch.setattr(sc, "_atleta", _atleta)
    monkeypatch.setattr(pss, "normalizar_plano",
                        lambda bruto, ctx, modelo_usado: {**_PLANO, "treinos": [
                            dict(t) for t in _PLANO["treinos"]]})
    arquivo = tmp_path / "plano.json"
    arquivo.write_text("{}")
    return str(arquivo)


def _args(arquivo, **extra):
    base = {"user_id": UID, "semana": BASE, "arquivo": arquivo, "simular": False,
            "base_versao": None}
    base.update(extra)
    return SimpleNamespace(**base)


async def _semana(fake_db):
    await fake_db.semanas.insert_one({
        "semana_inicio": SEG, "user_id": UID, "objetivo": "", "atualizado_em": "v1",
        "treinos": [{"data": SEX, "tipo": "FORCA", "duracao_min": 105,
                     "descricao": "Big gear"}],
    })


async def _sexta(fake_db):
    doc = await fake_db.semanas.find_one({"semana_inicio": SEG, "user_id": UID})
    return next(t for t in doc["treinos"] if t["data"] == SEX)


class TestBaseVersao:
    async def test_prompt_imprime_a_versao_da_semana_alvo(self, fake_db, sem_contexto, capsys):
        await _semana(fake_db)
        await sc.cmd_prompt(_args(sem_contexto))
        assert "### BASE_VERSAO: v1" in capsys.readouterr().out

    async def test_semana_ainda_inexistente_e_nova(self, fake_db, sem_contexto, capsys):
        await sc.cmd_prompt(_args(sem_contexto))
        assert "### BASE_VERSAO: nova" in capsys.readouterr().out

    async def test_sem_base_versao_nao_grava(self, fake_db, sem_contexto):
        await _semana(fake_db)
        with pytest.raises(SystemExit, match="Falta --base-versao"):
            await sc.cmd_salvar(_args(sem_contexto))
        assert (await _sexta(fake_db))["tipo"] == "FORCA"

    async def test_semana_mexida_pelo_chat_depois_do_prompt_nao_e_sobrescrita(
            self, fake_db, sem_contexto):
        """O caso de 01/11."""
        lida = "2026-11-01T22:40:00+00:00"
        await fake_db.semanas.insert_one({
            "semana_inicio": SEG, "user_id": UID, "objetivo": "", "atualizado_em": lida,
            "treinos": [{"data": SEX, "tipo": "Z2_LONGO", "duracao_min": 105,
                         "descricao": "Z2"}],
        })
        # prompt lido nessa versão; o atleta pede Força na sexta pelo chat...
        with sv.lote("chat"):
            await tss.criar_treino_dia(UID, SEX, "FORCA", 105, "Big gear")

        with pytest.raises(SystemExit, match="mudou depois do prompt") as erro:
            await sc.cmd_salvar(_args(sem_contexto, base_versao=lida))

        assert " — chat\n" in str(erro.value), "diz quem mexeu e quando"
        assert (await _sexta(fake_db))["tipo"] == "FORCA"

    async def test_versao_certa_grava_e_guarda_a_anterior(self, fake_db, sem_contexto):
        await _semana(fake_db)

        await sc.cmd_salvar(_args(sem_contexto, base_versao="v1"))

        assert (await _sexta(fake_db))["tipo"] == "Z2_LONGO"
        foto = await fake_db.semanas_versoes.find_one({"semana_inicio": SEG})
        assert foto["origem"] == "semana_claude"
        assert foto["doc"]["treinos"][0]["tipo"] == "FORCA"

    async def test_semana_nova_grava_com_base_nova(self, fake_db, sem_contexto):
        await sc.cmd_salvar(_args(sem_contexto, base_versao="nova"))
        assert (await _sexta(fake_db))["tipo"] == "Z2_LONGO"

    async def test_simular_dispensa_a_versao(self, fake_db, sem_contexto):
        await _semana(fake_db)
        await sc.cmd_salvar(_args(sem_contexto, simular=True))
        assert (await _sexta(fake_db))["tipo"] == "FORCA"


class TestDesfazer:
    async def test_desfaz_o_salvar(self, fake_db, sem_contexto, monkeypatch, capsys):
        async def _sem_garmin(user_id, ids):
            return None

        import app.services.chat_service as chat
        monkeypatch.setattr(chat, "_cancelar_no_garmin", _sem_garmin)
        await _semana(fake_db)
        await sc.cmd_salvar(_args(sem_contexto, base_versao="v1"))

        await sc.cmd_desfazer(SimpleNamespace(user_id=UID, alvo=SEG))

        assert (await _sexta(fake_db))["tipo"] == "FORCA"
        assert "semana_claude" in capsys.readouterr().out
