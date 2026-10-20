"""Rodagem contínua desenha (e manda pro relógio) o que o texto põe dentro dela.

Bug de origem: o Z2 Longo dizia "No meio da rodagem, 3 × 5 min acima de 100 rpm
com carga baixa (drill de giro)" e o gráfico, o .zwo e o workout do Garmin eram
95 min de Z2 liso — o atleta não tinha como saber QUANDO fazer o drill.
"""
import pytest

from app.services.garmin_workout_service import build_cycling_workout, preview_estrutura
from app.services.prescricao_service import parse_continuo

# A descrição do print do atleta (Z2 Longo, terça 20/10).
DESC_Z2 = (
    "120 min de base aeróbica em Z2 — rodagem em terreno ondulado, sem rampa longa. "
    "15 min de aquecimento em giro fácil, subindo de Z1 para Z2. 95 min em Z2 constante, "
    "ritmo conversacional, cadência 85-95 rpm: no trecho íngreme, troque para uma marcha "
    "mais leve antes de a FC sair de Z2. No meio da rodagem, 3 × 5 min acima de 100 rpm "
    "com carga baixa (drill de giro), 5 min normais entre eles. 10 min finais em giro "
    "fácil. Teto rígido de 120 min: é o maior volume da semana da prova, não o começo "
    "de um longão."
)


def _drills(segs):
    return [s for s in segs if s.get("insercao")]


class TestLeitura:
    def test_drill_de_giro_do_print(self):
        p = parse_continuo(DESC_Z2)
        assert (p["aquecimento_s"], p["zona_aquecimento"], p["volta_calma_s"]) == (900, 1, 600)
        (ins,) = p["insercoes"]
        assert (ins["series"], ins["esforco_s"], ins["recuperacao_s"]) == (3, 300, 300)
        assert ins["posicao"] == "meio" and ins["rotulo"] == "giro"
        # Giro sem zona escrita fica na zona da rodagem: o texto pede FC em Z2.
        assert ins["zona_esforco"] is None
        assert "100 rpm" in ins["nota"]

    @pytest.mark.parametrize("texto,rotulo,zona,posicao", [
        ("90 min Z2. No fim, 6 acelerações de 10 s em pé.", "aceleração", 5, "fim"),
        ("Rodagem Z2. Após 40 min de rodagem, 4×30s sprint Z5 com 2 min de recuperação Z1.",
         "sprint", 5, "apos"),
        ("2h em Z2. Depois do aquecimento, 3×8 min em marcha pesada 60 rpm Z3, 4 min Z2 entre eles.",
         "força", 3, "inicio"),
    ])
    def test_tipos_e_posicoes(self, texto, rotulo, zona, posicao):
        (ins,) = parse_continuo(texto)["insercoes"]
        assert (ins["rotulo"], ins["zona_esforco"], ins["posicao"]) == (rotulo, zona, posicao)

    @pytest.mark.parametrize("texto", [
        None, "", "Base aeróbica em Z2. Cadência: 85-95 rpm. Esforço controlado.",
        "Pedal leve em Z1. Recuperação ativa, esforço mínimo.",
    ])
    def test_rodagem_lisa_volta_none(self, texto):
        assert parse_continuo(texto) is None


class TestGrafico:
    def test_tres_drills_no_meio_da_rodagem(self):
        dados = preview_estrutura("Z2_LONGO", 120, descricao=DESC_Z2)
        segs = dados["segments"]
        drills = _drills(segs)
        assert len(drills) == 3
        assert {d["duracao_s"] for d in drills} == {300}
        assert all(d["zona"] == 2 and d["insercao"] == "giro" for d in drills)
        # No meio: o 1º drill começa depois de 1/3 da sessão e o último acaba antes de 2/3+.
        primeiro = next(i for i, s in enumerate(segs) if s.get("insercao"))
        inicio = sum(s["duracao_s"] for s in segs[:primeiro])
        assert 40 * 60 <= inicio <= 60 * 60
        assert (segs[0]["fase"], segs[0]["duracao_s"]) == ("warmup", 900)
        assert (segs[-1]["fase"], segs[-1]["duracao_s"]) == ("cooldown", 600)

    @pytest.mark.parametrize("dur", [60, 90, 120, 150, 240])
    def test_soma_fecha_com_a_duracao_do_dia(self, dur):
        """Invariante do round-trip com o Garmin (ver test_duracao_workout)."""
        dados = preview_estrutura("Z2_LONGO", dur, descricao=DESC_Z2)
        assert sum(s["duracao_s"] for s in dados["segments"]) == dados["total_s"] == dur * 60

    def test_aceleracoes_no_fim_ficam_antes_da_volta_a_calma(self):
        segs = preview_estrutura("Z2_LONGO", 90, descricao="90 min Z2. No fim, 6 acelerações de 10 s em pé.")["segments"]
        drills = _drills(segs)
        assert len(drills) == 6 and all(d["zona"] == 5 for d in drills)
        ultimo = max(i for i, s in enumerate(segs) if s.get("insercao"))
        depois = segs[ultimo + 1:]
        assert [s["fase"] for s in depois] == ["recovery", "cooldown"]

    def test_bloco_grande_demais_nao_vira_intervalado(self):
        """3×15 min Z3 num dia marcado Z2 é outro treino — fica contínuo."""
        desc = "15 min aquecimento. 3×15 min em Z3 com 5 min de recuperação Z1. 15 min volta à calma."
        segs = preview_estrutura("Z2_LONGO", 120, descricao=desc)["segments"]
        assert len(segs) == 3 and not _drills(segs)

    def test_sem_descricao_continua_no_molde(self):
        assert len(preview_estrutura("Z2_LONGO", 120)["segments"]) == 3


class TestRelogioEArquivo:
    def test_garmin_recebe_o_drill_com_a_nota(self):
        w = build_cycling_workout("Z2_LONGO", 120, "Z2", DESC_Z2)
        grupo = next(s for s in w.workoutSegments[0].workoutSteps if getattr(s, "workoutSteps", None))
        assert grupo.numberOfIterations == 3
        esforco = grupo.workoutSteps[0]
        assert esforco.endConditionValue == 300
        assert "100 rpm" in esforco.description
        assert "description" in esforco.model_dump(exclude_none=True)
        assert w.estimatedDurationInSecs == 120 * 60

    def test_zwo_avisa_o_drill(self):
        from app.services.zwo_service import build_zwo_xml
        xml = build_zwo_xml("Z2_LONGO", 120, nome="Z2", descricao=DESC_Z2)
        assert xml.count("Acima de 100 rpm com carga baixa") >= 3
        assert "Em 15s: Giro" in xml
