"""TESTE_FTP como categoria de verdade: classificador, reclassificação e protocolo.

Caso real, 13/12/2026: o teste de FTP de segunda (14/12) chegou ao card como
TIROS. O classificador não conhecia TESTE_FTP — o "FTP"/"Z4" do protocolo rendia
TEMPO, o "all-out"/"máximo" rendia TIROS e as acelerações "3×1 min em Z5" do
aquecimento dariam VO2MAX pela série principal. O assistente do chat também não
tinha o tipo na lista, e o envio pro Garmin reclassificava o dia a cada envio.
"""
import pytest

from app.services.ai_service import classificar_por_texto, tipo_definitivo
from app.services.garmin_workout_service import _teste_ftp, preview_estrutura
from app.services.plano_semana_service import (
    _DESCRICAO_PADRAO,
    limpar_descricao_planejada,
)

DESC = _DESCRICAO_PADRAO["TESTE_FTP"]


class TestClassificador:
    def test_descricao_padrao_e_teste(self):
        assert tipo_definitivo(DESC) == "TESTE_FTP"
        assert classificar_por_texto(DESC) == "TESTE_FTP"

    def test_nome_do_workout_do_app_e_teste(self):
        """O pull do Garmin classifica pelo nome "TESTE FTP — data" + notas."""
        assert classificar_por_texto("TESTE FTP — 2026-12-14", "20 min all-out em Z4") == "TESTE_FTP"

    @pytest.mark.parametrize("texto", [
        "TESTE FTP (20min): esforço máximo sustentável.",
        "⚡ Teste de FTP de 20 min",
        "TESTE_FTP 55 min",
        "FTP test — 20 min",
    ])
    def test_variacoes_de_abertura(self, texto):
        assert tipo_definitivo(texto) == "TESTE_FTP"

    def test_mencao_no_meio_nao_vira_teste(self):
        """Dia de recuperação que cita o teste de ontem continua recuperação."""
        desc = ("60 min de recuperação ativa em Z1, percurso plano. "
                "Ontem foi o teste de FTP e as pernas precisam soltar.")
        assert tipo_definitivo(desc) is None
        assert classificar_por_texto(desc) == "RECUPERACAO"

    def test_limpeza_da_descricao_nao_corta_a_abertura(self):
        """`limpar_rotulo_tipo_descricao` corta "Teste de FTP:" como rótulo; a
        descrição padrão não pode ter separador logo depois do nome."""
        assert limpar_descricao_planejada(DESC).startswith("Teste de FTP")


class TestProtocolo:
    def _segs(self, dur):
        return preview_estrutura("TESTE_FTP", dur, descricao=DESC)["segments"]

    def test_protocolo_de_coggan(self):
        segs = self._segs(55)
        assert segs[0]["fase"] == "warmup" and segs[0]["zona"] == 2
        assert segs[0]["duracao_s"] >= 600
        acel = [s for s in segs if s["zona"] == 5]
        assert len(acel) == 3 and all(s["duracao_s"] == 60 for s in acel)
        teste = [s for s in segs if s["duracao_s"] == 1200 and s["zona"] == 4]
        assert len(teste) == 1, "o bloco de 20 min que dá o número sumiu"
        assert segs[-1]["fase"] == "cooldown" and segs[-1]["zona"] == 1
        assert segs[-1]["duracao_s"] == 900

    def test_teste_vem_depois_das_aceleracoes(self):
        segs = self._segs(55)
        i_teste = next(i for i, s in enumerate(segs) if s["duracao_s"] == 1200)
        i_ult_acel = max(i for i, s in enumerate(segs) if s["zona"] == 5)
        assert i_ult_acel < i_teste
        # 3 min de giro leve entre a última aceleração e o teste
        assert segs[i_teste - 1]["zona"] == 1
        assert sum(s["duracao_s"] for s in segs[i_ult_acel + 1:i_teste]) == 60 + 180

    @pytest.mark.parametrize("dur", [40, 55, 62, 90])
    def test_duracao_fecha(self, dur):
        assert _teste_ftp(dur)[1] == dur * 60


@pytest.mark.asyncio
class TestReclassificacao:
    async def test_teste_ftp_salvo_nao_e_reclassificado(self, fake_db):
        from app.routes.workout import _reclassificar_impl
        seg = "2026-12-14"
        # Descrição antiga, sem abrir com "Teste de FTP" — o scorer a lê como TIROS.
        desc = ("Aquecimento 10 min; Ativacao 3x 1 min / 1 min leve; "
                "Esforco maximo 5 min all-out; Teste de FTP 20 min maxima media sustentavel")
        assert classificar_por_texto(desc) != "TESTE_FTP"
        await fake_db.semanas.insert_one({
            "semana_inicio": seg, "user_id": "u1", "objetivo": "",
            "treinos": [{"data": seg, "tipo": "TESTE_FTP", "duracao_min": 55, "descricao": desc}],
        })
        res = await _reclassificar_impl("u1", seg)
        doc = await fake_db.semanas.find_one({"semana_inicio": seg, "user_id": "u1"})
        assert doc["treinos"][0]["tipo"] == "TESTE_FTP"
        assert res["reclassificados"] == 0

    async def test_descricao_de_teste_corrige_o_tipo(self, fake_db):
        """O caso de 14/12: salvo como TIROS, prescrição de teste → vira TESTE_FTP."""
        from app.routes.workout import _reclassificar_impl
        seg = "2026-12-14"
        await fake_db.semanas.insert_one({
            "semana_inicio": seg, "user_id": "u1", "objetivo": "",
            "treinos": [{"data": seg, "tipo": "TIROS", "duracao_min": 55, "descricao": DESC}],
        })
        await _reclassificar_impl("u1", seg)
        doc = await fake_db.semanas.find_one({"semana_inicio": seg, "user_id": "u1"})
        assert doc["treinos"][0]["tipo"] == "TESTE_FTP"


def test_chat_oferece_o_tipo():
    from app.services.chat_service import _TOOLS as TOOLS
    adicionar = next(t for t in TOOLS if t["name"] == "adicionar_treino")
    assert "TESTE_FTP" in adicionar["input_schema"]["properties"]["tipo"]["enum"]
