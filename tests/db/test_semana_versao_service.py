"""Desfazer de verdade: a semana volta para a foto guardada, não para a memória do modelo.

Em 01/11/2026 o atleta tinha acabado de pôr Força/Big gear na sexta e tirado o
domingo pelo chat quando o `/semana` salvou um plano inteiro por cima. Ele pediu
ao chat para "desfazer" — e o modelo recriou a semana de memória, com 4h de Z2
num domingo que ele tinha mandado tirar. Sem histórico, a versão boa só voltou
garimpando log do servidor.

Estes testes travam:
- uma foto da semana antes de cada escrita no plano, UMA por ação (a mensagem
  do chat que mexe em sete dias é uma alteração só);
- o desfazer copia a foto, recua um passo por chamada e pula foto que não muda
  nada;
- o que não é plano não volta: dia com resultado, checklist da academia, e o
  workout do Garmin que deixa de valer sai para ser cancelado;
- toda escrita troca o carimbo de versão que o portal e o `/semana` conferem.
"""
import pytest

from app.services import semana_versao_service as sv
from app.services import treino_semana_service as tss

UID = "user-versao"
SEG = "2026-11-02"
TER, QUA, SEX, SAB, DOM = "2026-11-03", "2026-11-04", "2026-11-06", "2026-11-07", "2026-11-08"


def _dia(data, tipo="Z2_LONGO", dur=90, **extra):
    return {"data": data, "tipo": tipo, "duracao_min": dur,
            "descricao": f"{tipo} {dur} min", **extra}


async def _semana(fake_db, treinos, **extra):
    await fake_db.semanas.insert_one({
        "semana_inicio": SEG, "user_id": UID, "objetivo": "", "treinos": treinos,
        "atualizado_em": "v0", **extra,
    })


async def _doc(fake_db):
    return await fake_db.semanas.find_one({"semana_inicio": SEG, "user_id": UID})


def _por_data(doc):
    return {t["data"]: t for t in doc["treinos"]}


class TestFotoAntesDeEscrever:
    async def test_mensagem_do_chat_com_varios_dias_e_uma_foto_so(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105), _dia(SAB, dur=240),
                                _dia(DOM, "DESCANSO", None)])

        with sv.lote("chat"):
            await tss.criar_treino_dia(UID, SEX, "Z2_LONGO", 105, "Z2")
            await tss.criar_treino_dia(UID, DOM, "Z2_LONGO", 240, "Z2")
            await tss.ajustar_treino_dia(UID, SAB, duracao_min=200)

        assert await fake_db.semanas_versoes.count_documents({}) == 1
        foto = await fake_db.semanas_versoes.find_one({})
        assert foto["origem"] == "chat"
        assert _por_data(foto["doc"])[SEX]["tipo"] == "FORCA"

    async def test_mover_grava_dois_dias_mas_e_uma_alteracao(self, fake_db):
        await _semana(fake_db, [_dia(QUA, "TIROS", 75), _dia(SEX, "FORCA", 105)])

        await tss.mover_treino(UID, QUA, SEX, "swap")

        assert await fake_db.semanas_versoes.count_documents({}) == 1

    async def test_mensagens_diferentes_sao_passos_diferentes(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])

        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=80)

        assert await fake_db.semanas_versoes.count_documents({}) == 2

    async def test_toda_escrita_troca_o_carimbo_de_versao(self, fake_db):
        """Sem isto o portal e o /semana não percebem que o chat mexeu na semana."""
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])

        await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)

        assert (await _doc(fake_db))["atualizado_em"] != "v0"

    async def test_semana_inexistente_nao_tem_foto(self, fake_db):
        await tss.criar_treino_dia(UID, SEX, "FORCA", 105, "Big gear")
        assert await fake_db.semanas_versoes.count_documents({}) == 0

    async def test_guarda_no_maximo_as_ultimas_fotos(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        for i in range(sv._MAX_VERSOES + 5):
            with sv.lote("chat"):
                await tss.ajustar_treino_dia(UID, SEX, duracao_min=60 + i)

        assert await fake_db.semanas_versoes.count_documents({}) == sv._MAX_VERSOES


class TestDesfazer:
    async def test_volta_todos_os_dias_da_ultima_mensagem(self, fake_db):
        """O caso de 01/11: Força na sexta e domingo de folga voltam juntos."""
        await _semana(fake_db, [_dia(SEX, "FORCA", 105), _dia(SAB, dur=240),
                                _dia(DOM, "DESCANSO", None)])
        with sv.lote("chat"):
            await tss.criar_treino_dia(UID, SEX, "Z2_LONGO", 105, "Z2")
            await tss.criar_treino_dia(UID, DOM, "Z2_LONGO", 240, "Z2")

        r = await sv.restaurar_versao_anterior(UID, SEG)

        dias = _por_data(await _doc(fake_db))
        assert dias[SEX]["tipo"] == "FORCA"
        assert dias[DOM]["tipo"] == "DESCANSO"
        assert dias[SAB]["duracao_min"] == 240
        assert r["dias_restaurados"] == [SEX, DOM]
        assert r["origem_desfeita"] == "chat"

    async def test_desfazer_troca_o_carimbo_de_versao(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        antes = (await _doc(fake_db))["atualizado_em"]

        await sv.restaurar_versao_anterior(UID, SEG)

        assert (await _doc(fake_db))["atualizado_em"] != antes

    async def test_duas_vezes_recua_dois_passos(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=80)

        await sv.restaurar_versao_anterior(UID, SEG)
        assert _por_data(await _doc(fake_db))[SEX]["duracao_min"] == 90
        await sv.restaurar_versao_anterior(UID, SEG)
        assert _por_data(await _doc(fake_db))[SEX]["duracao_min"] == 105

        with pytest.raises(LookupError):
            await sv.restaurar_versao_anterior(UID, SEG)

    async def test_foto_igual_a_semana_atual_e_pulada(self, fake_db):
        """O portal salva sem ter mudado nada; isso não pode virar um passo vazio."""
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        await sv.guardar_versao(UID, SEG, "portal")   # salvamento sem mudança

        await sv.restaurar_versao_anterior(UID, SEG)

        assert _por_data(await _doc(fake_db))[SEX]["duracao_min"] == 105

    async def test_dia_com_resultado_nao_volta(self, fake_db):
        await _semana(fake_db, [_dia(TER, "TEMPO", 90), _dia(SEX, "FORCA", 105)])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, TER, duracao_min=60)
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        await fake_db.semanas.update_one(
            {"semana_inicio": SEG, "user_id": UID, "treinos.data": TER},
            {"$set": {"treinos.$.resultado": {"duracao_min": 62}}})

        await sv.restaurar_versao_anterior(UID, SEG)

        dias = _por_data(await _doc(fake_db))
        assert dias[TER]["duracao_min"] == 60, "o plano de um dia feito é histórico"
        assert dias[TER]["resultado"] == {"duracao_min": 62}
        assert dias[SEX]["duracao_min"] == 105

    async def test_checklist_da_academia_fica(self, fake_db):
        await _semana(fake_db, [_dia(TER, "TEMPO", 90)])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, TER, duracao_min=60)
        await fake_db.semanas.update_one(
            {"semana_inicio": SEG, "user_id": UID, "treinos.data": TER},
            {"$set": {"treinos.$.execucao": {"sensacao": 4}}})

        await sv.restaurar_versao_anterior(UID, SEG)

        assert _por_data(await _doc(fake_db))[TER]["execucao"] == {"sensacao": 4}

    async def test_workout_do_garmin_que_deixa_de_valer_sai_para_cancelar(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105, garmin_workout_id="gid-forca")])
        with sv.lote("chat"):
            await tss.criar_treino_dia(UID, SEX, "Z2_LONGO", 105, "Z2")
        # O atleta reenviou a semana: a sexta nova subiu pro relógio.
        await fake_db.semanas.update_one(
            {"semana_inicio": SEG, "user_id": UID, "treinos.data": SEX},
            {"$set": {"treinos.$.garmin_workout_id": "gid-z2"}})

        r = await sv.restaurar_versao_anterior(UID, SEG)

        sexta = _por_data(await _doc(fake_db))[SEX]
        assert sexta["tipo"] == "FORCA"
        # O id da foto já foi apagado do Garmin quando a sexta mudou: não volta.
        assert sexta["garmin_workout_id"] is None
        assert r["garmin_ids_cancelar"] == ["gid-z2"]

    async def test_extras_nao_entram_no_desfazer(self, fake_db):
        extra = {"data": SEX, "tipo": "ACADEMIA", "duracao_min": 60,
                 "origem": "extra", "id": "x1"}
        await _semana(fake_db, [_dia(SEX, "FORCA", 105), extra])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)

        await sv.restaurar_versao_anterior(UID, SEG)

        treinos = (await _doc(fake_db))["treinos"]
        assert [t for t in treinos if t.get("origem") == "extra"] == [extra]

    async def test_sem_semana_desfaz_a_ultima_alterada(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        outra = "2026-11-09"
        await fake_db.semanas.insert_one({
            "semana_inicio": outra, "user_id": UID, "objetivo": "",
            "treinos": [_dia("2026-11-13", "TIROS", 60)]})
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, "2026-11-13", duracao_min=45)

        r = await sv.restaurar_versao_anterior(UID)

        assert r["semana_inicio"] == outra
        assert _por_data(await _doc(fake_db))[SEX]["duracao_min"] == 90

    async def test_nao_mexe_na_semana_de_outro_atleta(self, fake_db):
        await _semana(fake_db, [_dia(SEX, "FORCA", 105)])
        with sv.lote("chat"):
            await tss.ajustar_treino_dia(UID, SEX, duracao_min=90)

        with pytest.raises(LookupError):
            await sv.restaurar_versao_anterior("outro-atleta", SEG)
