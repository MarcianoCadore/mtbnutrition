"""Watts escritos pelo atleta são a prescrição — não a faixa da zona.

Bug de origem (23/12/2026): o atleta mandou "Limiar Z4 10 min 301–310 W" e o
gráfico/relógio mostraram 288–333 W, a Z4 calculada do FTP dele (91–105%). A
estrutura também saiu do molde do TEMPO: 30 min de aquecimento e nada dos 20 min
de Z2 depois dos blocos.
"""
import json
import xml.etree.ElementTree as ET

import pytest

from app.services.config_service import calc_zonas_potencia
from app.services.erg_service import build_erg_xml
from app.services.garmin_workout_service import build_cycling_workout, preview_estrutura
from app.services.prescricao_service import parse_etapas
from app.services.zwo_service import build_zwo_xml

FTP = 317
ZW = {z["zona"]: {"min": z["min"], "max": z["max"]} for z in calc_zonas_potencia(FTP)}
ZB = {1: {"min": 120, "max": 141}, 2: {"min": 142, "max": 154}, 3: {"min": 155, "max": 161},
      4: {"min": 162, "max": 172}, 5: {"min": 173, "max": 185}}

# Como o chat gravou o treino (com os watts certos).
NARRADO = (
    "Aquecimento Z2: 20 min (180–210 W). Limiar Z4: 3 blocos de 10 min (301–310 W) com "
    "5 min de recuperação (140–160 W) entre eles. Resistência Z2: 20 min (190–220 W). "
    "Desaquecimento: 10 min (120–150 W). Total: 90 min."
)
# Como o atleta colou (tabela do ChatGPT).
TABELA = """Etapa Duração Potência
Aquecimento Z2 20 min 180–210 W
Limiar Z4 10 min 301–310 W
Recuperação 5 min 140–160 W
Limiar Z4 10 min 301–310 W
Recuperação 5 min 140–160 W
Limiar Z4 10 min 301–310 W
Resistência Z2 20 min 190–220 W
Desaquecimento 10 min 120–150 W
Total 90 min"""

ESPERADO = [  # (fase, minutos, watts)
    ("warmup", 20, (180, 210)),
    ("interval", 10, (301, 310)), ("recovery", 5, (140, 160)),
    ("interval", 10, (301, 310)), ("recovery", 5, (140, 160)),
    ("interval", 10, (301, 310)),
    ("interval", 20, (190, 220)),
    ("cooldown", 10, (120, 150)),
]


@pytest.mark.parametrize("texto", [NARRADO, TABELA])
class TestGraficoComOsWattsDoAtleta:
    def test_etapas_na_ordem_com_os_watts_escritos(self, texto):
        segs = preview_estrutura("TEMPO", 90, ZB, ZW, descricao=texto)["segments"]
        assert [(s["fase"], s["duracao_s"] // 60, (s["min"], s["max"])) for s in segs] == ESPERADO
        assert all(s["unidade"] == "W" for s in segs)

    def test_zona_do_bloco_sai_dos_watts_quando_o_texto_nao_diz(self, texto):
        segs = preview_estrutura("TEMPO", 90, ZB, ZW, descricao=texto)["segments"]
        assert [s["zona"] for s in segs if s["fase"] == "interval"][:3] == [4, 4, 4]
        assert {s["zona"] for s in segs if s["fase"] == "recovery"} == {1}

    def test_relogio_recebe_os_watts_escritos(self, texto):
        w = build_cycling_workout("TEMPO", 90, "x", texto, zonas_bpm=ZB, zonas_watts=ZW,
                                  primario="watts")
        d = w.model_dump(exclude_none=True)
        assert d["estimatedDurationInSecs"] == 90 * 60
        alvos = []

        def walk(steps, vezes=1):
            for s in steps:
                if "workoutSteps" in s:
                    for _ in range(s["numberOfIterations"]):
                        walk(s["workoutSteps"])
                    continue
                assert s["targetType"]["workoutTargetTypeKey"] == "power"
                alvos.append((s["targetValueOne"], s["targetValueTwo"]))
        walk(d["workoutSegments"][0]["workoutSteps"])
        assert alvos == [tuple(float(x) for x in w_) for _, _, w_ in ESPERADO]
        # As marcas internas não podem ir ao Garmin.
        assert "wattsEscritos" not in json.dumps(d) and "zonaEscrita" not in json.dumps(d)


def test_zwo_e_erg_usam_os_watts_escritos():
    zwo = ET.fromstring(build_zwo_xml("TEMPO", 90, descricao=NARRADO, ftp=FTP)).find("workout")
    limiar = [b for b in zwo.findall("SteadyState") if b.get("Duration") == "600"]
    assert len(limiar) == 3
    assert all(round(float(b.get("Power")) * FTP) == 306 for b in limiar)   # meio de 301–310

    erg = build_erg_xml("TEMPO", 90, zonas_watts=ZW, descricao=NARRADO, ftp=FTP)
    assert erg.count('Duration="600" Power="306"') == 3
    assert 'StartPower="180" EndPower="210"' in erg


def test_entre_eles_nao_poe_pausa_depois_do_ultimo_bloco():
    etapas = parse_etapas(NARRADO, 90)
    serie = next(e for e in etapas if e["fase"] == "serie")
    assert serie["series"] == 3 and serie["so_entre"] is True


@pytest.mark.parametrize("texto,duracao", [
    # Descrição da IA, só com zonas: continua nos parsers de série/rodagem.
    ("3x10 min em Z3 com 5 min de recuperação Z2. Esforço moderado-alto sustentado.", 70),
    # Watts numa inserção de rodagem: o texto não é a sessão inteira em etapas.
    ("90 min de rodagem em Z2. No meio, 3×5 min a 250 W com 3 min de recuperação entre eles.", 90),
    # Etapas que não somam a duração do dia.
    ("Aquecimento 20 min (180–210 W). Bloco 10 min (300 W).", 90),
])
def test_texto_que_nao_e_sessao_em_etapas_fica_com_os_outros_parsers(texto, duracao):
    assert parse_etapas(texto, duracao) is None
