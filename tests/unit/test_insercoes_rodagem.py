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


# Quarta 21/10 e sexta 23/10 — o texto narra a sessão em ordem ("Depois, …") e
# escreve a quantidade por extenso ("três aberturas de 2 min").
DESC_QUARTA = (
    "90 min de rodagem em Z2 com aberturas de ritmo de prova — começo da mini-descarga. "
    "20 min de aquecimento progressivo, de Z1 até Z2. 45 min de base aeróbica em Z2, "
    "cadência 85-95 rpm. Depois, três aberturas de 2 min em Z4, no ritmo que você quer "
    "sustentar na XCO, com 5 min em Z2 entre elas. 10 min finais em giro fácil. As "
    "aberturas lembram o corpo da intensidade da prova sem gastar nada: se a terceira "
    "sair mais fraca que a primeira, pare nela.\n\n"
    "🎯 Alvo — Sem medidor (FC): Zona 1 107-141 · Zona 2 142-149 · Zona 3 150-157 · "
    "Zona 4 158-176 · Zona 5 177-192 bpm"
)
DESC_SEXTA = (
    "40 min de rodagem de ativação em Z2 — véspera da XCO. 15 min de giro fácil de Z1 "
    "para Z2, cadência 90-100 rpm. Depois, três acelerações de 15 s em pé, fortes, com "
    "3 min de giro fácil entre elas. Complete os 40 min em Z2 de base aeróbica e encerre. "
    "Se der, faça no percurso da prova para reconhecer as linhas do single track e a "
    "primeira curva depois da largada, sem arriscar nos obstáculos."
)


def _linha_do_tempo(segs):
    """[(início_min, fase, zona, duração_s, inserção)] — como o atleta lê o gráfico."""
    t, out = 0, []
    for s in segs:
        out.append((t / 60, s["fase"], s["zona"], s["duracao_s"], s.get("insercao")))
        t += s["duracao_s"]
    return out


class TestSessaoNarradaEmOrdem:
    def test_quarta_aberturas_z4_depois_dos_45_min(self):
        segs = preview_estrutura("Z2_LONGO", 90, descricao=DESC_QUARTA)["segments"]
        linha = _linha_do_tempo(segs)
        aberturas = [l for l in linha if l[4] == "abertura"]
        assert len(aberturas) == 3
        assert all(l[2] == 4 and l[3] == 120 for l in aberturas)
        # 20 min de aquecimento + 45 min de Z2 = a 1ª abertura sai aos 64-65 min.
        assert 63 <= aberturas[0][0] <= 65
        # Pausa de 5 min em Z2 entre elas.
        assert aberturas[1][0] - aberturas[0][0] == 7
        assert linha[0][1:4] == ("warmup", 1, 1200)
        assert linha[-1][1:4] == ("cooldown", 1, 600)
        assert sum(s["duracao_s"] for s in segs) == 90 * 60

    def test_sexta_aceleracoes_logo_depois_do_giro(self):
        segs = preview_estrutura("Z2_LONGO", 40, descricao=DESC_SEXTA)["segments"]
        linha = _linha_do_tempo(segs)
        acel = [l for l in linha if l[4] == "aceleração"]
        assert len(acel) == 3 and all(l[2] == 5 and l[3] == 15 for l in acel)
        assert acel[0][0] == 15            # os 15 min de giro fácil são o aquecimento
        # "Complete os 40 min em Z2 e encerre": sem 15 min de Z1 inventados no fim.
        assert linha[-1][1] == "cooldown" and linha[-1][3] == 300
        assert sum(s["duracao_s"] for s in segs) == 40 * 60

    def test_garmin_da_quarta_tem_o_grupo_de_aberturas(self):
        w = build_cycling_workout("Z2_LONGO", 90, "Z2", DESC_QUARTA,
                                  zonas_bpm={z: {"min": 100 + z * 10, "max": 109 + z * 10} for z in range(1, 6)})
        grupo = next(s for s in w.workoutSegments[0].workoutSteps if getattr(s, "workoutSteps", None))
        esforco = grupo.workoutSteps[0]
        assert grupo.numberOfIterations in (2, 3)
        assert esforco.endConditionValue == 120
        assert (esforco.targetValueOne, esforco.targetValueTwo) == (140, 149)   # Z4 do atleta
        assert w.estimatedDurationInSecs == 90 * 60


class TestCadenciaNoRelogio:
    ZONAS = {z: {"min": 100 + z * 10, "max": 109 + z * 10} for z in range(1, 6)}

    def _drill(self, w):
        grupo = next(s for s in w.workoutSegments[0].workoutSteps if getattr(s, "workoutSteps", None))
        return grupo.workoutSteps[0]

    def test_drill_de_giro_alerta_pela_cadencia_com_fc_de_apoio(self):
        """"Acima de 100 rpm": o Edge cobra 100-120 rpm e mostra a FC Z2 do lado."""
        drill = self._drill(build_cycling_workout("Z2_LONGO", 120, "Z2", DESC_Z2, zonas_bpm=self.ZONAS))
        assert drill.targetType["workoutTargetTypeKey"] == "cadence"
        assert (drill.targetValueOne, drill.targetValueTwo) == (100, 120)
        assert drill.secondaryTargetType["workoutTargetTypeKey"] == "heart.rate"
        assert (drill.secondaryTargetValueOne, drill.secondaryTargetValueTwo) == (120, 129)

    def test_sem_zonas_a_cadencia_fica_de_secundaria(self):
        drill = self._drill(build_cycling_workout("Z2_LONGO", 120, "Z2", DESC_Z2))
        assert drill.targetType["workoutTargetTypeKey"] == "heart.rate.zone"
        assert drill.secondaryTargetType["workoutTargetTypeKey"] == "cadence"

    def test_rodagem_nao_ganha_alvo_de_cadencia(self):
        """A cadência 85-95 da rodagem não vira alerta: no MTB a subida derruba o
        giro o tempo todo e o Edge apitaria a sessão inteira."""
        w = build_cycling_workout("Z2_LONGO", 120, "Z2", DESC_Z2, zonas_bpm=self.ZONAS)
        soltos = [s for s in w.workoutSegments[0].workoutSteps if not getattr(s, "workoutSteps", None)]
        assert all(s.targetType["workoutTargetTypeKey"] != "cadence" for s in soltos)

    def test_forca_cobra_a_cadencia_baixa_do_bloco(self):
        desc = ("15 min aquecimento. 6×8 min cadência 50-58 rpm marcha pesada Z3. "
                "Recuperação 3 min Z1. 10 min volta à calma.")
        drill = self._drill(build_cycling_workout("FORCA", 90, "Força", desc, zonas_bpm=self.ZONAS))
        assert drill.targetType["workoutTargetTypeKey"] == "cadence"
        assert (drill.targetValueOne, drill.targetValueTwo) == (50, 58)

    def test_grafico_mostra_a_cadencia_no_tooltip(self):
        segs = preview_estrutura("Z2_LONGO", 120, descricao=DESC_Z2)["segments"]
        assert {s["cadencia"] for s in _drills(segs)} == {"100–120 rpm"}


@pytest.mark.parametrize("texto,series,esforco_s", [
    ("15 min aquecimento. Três blocos de 12 min em Z3 com 5 min de recuperação Z2.", 3, 720),
    ("Quatro subidas de 6 min em Z4, descendo em Z1 por 4 min de recuperação.", 4, 360),
])
def test_quantidade_por_extenso_na_serie_principal(texto, series, esforco_s):
    from app.services.prescricao_service import parse_prescricao
    p = parse_prescricao(texto)
    assert (p["series"], p["esforco_s"]) == (series, esforco_s)
