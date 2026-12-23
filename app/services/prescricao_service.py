"""Leitura da PRESCRIÇÃO escrita na descrição do treino.

A descrição é a fonte da verdade do que o atleta vai fazer — é o texto que ele lê
no card ("3×15 min em Z3/Z4 com 5 min de recuperação Z1 entre cada bloco"). O
gráfico do portal, o .zwo e o workout enviado ao Garmin saíam só do molde fixo do
tipo (TEMPO = blocos de 10 min), então um treino descrito com 3 blocos de 15 min
era desenhado com 5 blocos de 10 — o desenho contradizia o texto logo abaixo dele.

Aqui os números da série principal (quantos blocos, de quanto tempo, em que zona,
com quanta recuperação) e das pontas (aquecimento e volta à calma) saem do texto.
O que o texto NÃO disser volta None, e quem chama completa com o molde do tipo
(garmin_workout_service._MOLDES_INTERVALADO) — nunca se chuta um número.

Faixa de zona ("Z3/Z4", "Z1→Z2"): vale a PRIMEIRA zona citada. O relógio aceita
uma faixa só por step e o piso é o que o atleta precisa segurar; é também o que os
moldes já mandavam, então ler a descrição muda a ESTRUTURA do treino sem mexer no
alvo que o aparelho vinha alertando.
"""

import re

# Unidades como a IA escreve: "15 min", "15min", "15 minutos", "30s", "30 seg".
_MIN = r"min(?:\.|utos?)?"
_SEG = r"s(?:eg(?:\.|undos?)?)?"
_NUM = r"\d+(?:[.,]\d+)?"
_UNID = rf"(?P<unid>{_MIN}|{_SEG})"

# Quantidade em algarismo ou por extenso — a IA escreve "três aberturas de 2 min"
# tanto quanto "3 × 2 min".
_EXTENSO = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "tres": 3,
            "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9,
            "dez": 10, "doze": 12, "quinze": 15, "vinte": 20}
_QTD = r"\d{1,2}|" + "|".join(sorted(_EXTENSO, key=len, reverse=True))

# Série principal. Duas escritas cobrem o que aparece nas descrições:
#   "3×15 min", "10x30s", "3 × (15 min + 5 min)"   →  N × duração
#   "3 blocos de 15 min", "três aberturas de 2 min" →  N <esforço> de duração
_SERIE_RES = (
    re.compile(rf"(?P<n>\d{{1,2}})\s*[x×]\s*\(?\s*(?P<dur>{_NUM})\s*{_UNID}\b", re.IGNORECASE),
    re.compile(
        rf"\b(?P<n>{_QTD})\s*(?:blocos?|s[ée]ries?|tiros?|sprints?|intervalos?|"
        rf"repeti[çc][õo]es|reps?|aberturas?|acelera[çc](?:[õo]es|[ãa]o)|arrancadas?|"
        rf"est[íi]mulos?|esfor[çc]os?|picos?|subidas?|rampas?)"
        rf"\s*(?:de\s*)?(?P<dur>{_NUM})\s*{_UNID}\b",
        re.IGNORECASE,
    ),
)


def _contagem(txt: str) -> int:
    return int(txt) if txt.isdigit() else _EXTENSO[txt.lower()]

# "Z3", "Z 4", "Z3/Z4". NÃO casa "Zona 3" — é assim que a legenda de alvos
# (plano_semana_service._legenda_alvos) escreve as faixas de bpm/watts do atleta,
# e ela não pode ser lida como prescrição.
_ZONA_RE = re.compile(r"\bz\s*([1-5])\b", re.IGNORECASE)

_REC_PALAVRA = (r"recupera\w*|recup\.?|soltura|descanso|entre\s+(?:cada|os|as)?\s*(?:blocos?|s[ée]ries?|tiros?)"
                r"|entre\s+(?:eles|elas)")
# "5 min de recuperação Z1" (número antes) e "Recuperação 3.5 min Z1" (depois).
_REC_RES = (
    re.compile(rf"({_NUM})\s*{_UNID}\b[^.\n]{{0,25}}?(?:{_REC_PALAVRA})", re.IGNORECASE),
    re.compile(rf"(?:{_REC_PALAVRA})[^.\n]{{0,25}}?({_NUM})\s*{_UNID}\b", re.IGNORECASE),
)

_AQUECIMENTO = r"aquecimento|aquecer|aquecendo"
# "10 min finais em giro fácil" é como a IA costuma fechar a rodagem longa.
_VOLTA_CALMA = (r"volta\s*[àa]\s*calma|volta-calma|desaquecimento|desaquecer|soltura\s+final|finais"
                r"|depois\s+da\s+chegada")

# Marcadores da legenda de alvos anexada pelo app: dali pra baixo é tabela de
# bpm/watts, não prescrição.
_FIM_DA_PRESCRICAO = re.compile(r"^\s*(?:🎯|⚡)", re.MULTILINE)

# Limites de sanidade — fora disto o texto não estava descrevendo uma série.
_SERIES_MIN, _SERIES_MAX = 2, 30
_ESFORCO_MIN_S, _ESFORCO_MAX_S = 10, 45 * 60
_RECUP_MIN_S, _RECUP_MAX_S = 10, 30 * 60
_PONTA_MIN_S, _PONTA_MAX_S = 60, 60 * 60


# Cadência prescrita para o esforço → faixa (piso, teto) em rpm. Vai como alvo de
# cadência no step do relógio: é ele que avisa "aumente o giro" no meio do drill.
_CAD_FAIXA = re.compile(r"(\d{2,3})\s*(?:[-–]|a|até)\s*(\d{2,3})\s*rpm", re.IGNORECASE)
_CAD_ACIMA = re.compile(r"(?:acima\s+de|mais\s+de|pelo\s+menos|>)\s*(\d{2,3})\s*rpm", re.IGNORECASE)
_CAD_ABAIXO = re.compile(r"(?:abaixo\s+de|menos\s+de|<)\s*(\d{2,3})\s*rpm", re.IGNORECASE)
_CAD_UNICA = re.compile(r"(\d{2,3})\s*rpm", re.IGNORECASE)
_CAD_MARGEM = 20     # "acima de 100 rpm" → 100-120: teto que ainda é pedalar, não girar solto


def _cadencia(trecho: str) -> tuple[int, int] | None:
    if m := _CAD_FAIXA.search(trecho):
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
    elif m := _CAD_ACIMA.search(trecho):
        lo = int(m.group(1)); hi = lo + _CAD_MARGEM
    elif m := _CAD_ABAIXO.search(trecho):
        hi = int(m.group(1)); lo = hi - _CAD_MARGEM
    elif m := _CAD_UNICA.search(trecho):
        lo, hi = int(m.group(1)) - 5, int(m.group(1)) + 5
    else:
        return None
    return (lo, hi) if 30 <= lo < hi <= 160 else None


def _segundos(valor: str, unidade: str) -> int:
    n = float(valor.replace(",", "."))
    return round(n * 60) if unidade.lower().startswith("m") else round(n)


def _frases(texto: str) -> list[str]:
    """Quebra em frases. O ponto de "3.5 min" não separa nada — só o ponto que
    não é seguido de dígito."""
    return [f for f in re.split(r"(?:\.(?!\d)|[;\n])", texto) if f.strip()]


def _zonas(trecho: str) -> list[int]:
    return [int(m.group(1)) for m in _ZONA_RE.finditer(trecho)]


def _primeira_zona(trecho: str) -> int | None:
    z = _zonas(trecho)
    return z[0] if z else None


# Fronteira entre trechos de uma mesma frase: "Aquecimento até Z2 + 4×4 min Z5 +
# Volta à calma em Z1". A vírgula não separa: "15 min de aquecimento em giro
# fácil, subindo de Z1 para Z2" é um trecho só.
_TRECHO_SEP = re.compile(r"\+")


def _zona_do_trecho(frase: str, ini: int, fim: int) -> int | None:
    """Zona citada no trecho da ponta, não na frase inteira.

    A IA costuma narrar o treino numa frase só, ligada por "+". Pegar a primeira
    zona da frase dava à volta à calma em Z1 a zona do aquecimento ("até Z2") —
    e o .zwo, o gráfico e o relógio fechavam o treino em Z2.
    """
    seps = [m.start() for m in _TRECHO_SEP.finditer(frase)]
    a = max((s + 1 for s in seps if s < ini), default=0)
    b = min((s for s in seps if s >= fim), default=len(frase))
    # Primeiro o que vem depois do começo da ponta ("Volta à calma de 18 min em Z1"),
    # depois o que vem antes dela no mesmo trecho ("Z1 nos 10 min finais").
    return _primeira_zona(frase[ini:b]) or _primeira_zona(frase[a:ini])


def _ponta(frases: list[str], palavras: str) -> tuple[int | None, int | None]:
    """(duração, zona) do aquecimento ou da volta à calma, procurados nos dois
    sentidos: "15 min aquecimento" e "Aquecimento: 10 min"."""
    antes = re.compile(rf"({_NUM})\s*{_UNID}\b[^.\n]{{0,25}}?(?:{palavras})", re.IGNORECASE)
    depois = re.compile(rf"(?:{palavras})[^.\n]{{0,25}}?({_NUM})\s*{_UNID}\b", re.IGNORECASE)
    for frase in frases:
        for padrao in (antes, depois):
            m = padrao.search(frase)
            if not m:
                continue
            segundos = _segundos(m.group(1), m.group("unid"))
            if not (_PONTA_MIN_S <= segundos <= _PONTA_MAX_S):
                continue
            return segundos, _zona_do_trecho(frase, m.start(), m.end())
    return None, None


def _recuperacao(frases: list[str], i_serie: int, resto_da_frase: str) -> tuple[int | None, int | None]:
    """(duração, zona) da recuperação entre os blocos: no que vem DEPOIS da série
    na mesma frase, ou na frase seguinte.

    Nunca na frase inteira: em "3x10 min Z3, recuperação Z2" (que não diz de
    quanto é a recuperação) o "10 min" do próprio bloco viraria a recuperação."""
    for trecho in (resto_da_frase, *frases[i_serie + 1:i_serie + 2]):
        for padrao in _REC_RES:
            m = padrao.search(trecho)
            if not m:
                continue
            segundos = _segundos(m.group(1), m.group("unid"))
            if not (_RECUP_MIN_S <= segundos <= _RECUP_MAX_S):
                continue
            # A zona da recuperação é a que vem LOGO DEPOIS do "5 min" ("5 min de
            # recuperação Z1"). Procurar na frase inteira pegaria a zona do
            # esforço, que costuma vir antes.
            return segundos, _primeira_zona(trecho[m.end("unid"):])
    return None, None


def parse_prescricao(descricao: str | None) -> dict | None:
    """Extrai a estrutura descrita no texto.

    Retorna None quando o texto não traz uma série principal legível (treino
    contínuo, descrição vaga ou vazia) — aí o molde do tipo continua valendo.
    Campos ausentes voltam None: quem chama completa com o molde.
    """
    if not descricao or not descricao.strip():
        return None

    texto = _FIM_DA_PRESCRICAO.split(descricao)[0]
    frases = _frases(texto)

    # Série dominante: a que soma mais tempo de esforço. Descrições que citam uma
    # série secundária ("+ 3×20s de acelerações no fim") não podem virar o treino.
    melhor = None
    for i, frase in enumerate(frases):
        for padrao in _SERIE_RES:
            for m in padrao.finditer(frase):
                n = _contagem(m.group("n"))
                esforco_s = _segundos(m.group("dur"), m.group("unid"))
                if not (_SERIES_MIN <= n <= _SERIES_MAX):
                    continue
                if not (_ESFORCO_MIN_S <= esforco_s <= _ESFORCO_MAX_S):
                    continue
                if melhor is None or n * esforco_s > melhor[0]:
                    melhor = (n * esforco_s, n, esforco_s, i, frase[m.end():])
    if melhor is None:
        return None

    _, series, esforco_s, i_serie, resto = melhor

    # Zona do esforço: a que aparece depois do "N×D min" e antes de se falar em
    # recuperação (senão a Z1 da recuperação viraria o alvo do bloco).
    corte = re.search(_REC_PALAVRA, resto, re.IGNORECASE)
    qualificacao = resto[:corte.start()] if corte else resto
    zona_esforco = _primeira_zona(qualificacao)
    if zona_esforco is None:
        zona_esforco = _primeira_zona(frases[i_serie])

    recuperacao_s, zona_recuperacao = _recuperacao(frases, i_serie, resto)
    aquecimento_s, zona_aquecimento = _ponta(frases, _AQUECIMENTO)
    volta_calma_s, zona_volta_calma = _ponta(frases, _VOLTA_CALMA)

    return {
        "series": series,
        "esforco_s": esforco_s,
        "zona_esforco": zona_esforco,
        "recuperacao_s": recuperacao_s,
        "zona_recuperacao": zona_recuperacao,
        "aquecimento_s": aquecimento_s,
        "zona_aquecimento": zona_aquecimento,
        "volta_calma_s": volta_calma_s,
        "zona_volta_calma": zona_volta_calma,
        "cadencia": _cadencia(qualificacao),
    }


# ── Rodagem contínua com inserções ────────────────────────────────────────────
#
# Z2_LONGO e RECUPERACAO não têm série principal: o miolo é um bloco só. Mas a
# descrição costuma pôr um trabalho curto dentro dele — "No meio da rodagem,
# 3 × 5 min acima de 100 rpm com carga baixa (drill de giro)", "6 acelerações de
# 10 s no fim". Sem ler isso o gráfico e o relógio mostravam 95 min de Z2 liso, e
# o atleta não tinha como saber QUANDO fazer o que o texto pedia.

# Onde a inserção entra na rodagem. Sem marcador, vai pro meio.
# "Depois, três aberturas": o texto está narrando a sessão em ordem, e a
# inserção começa onde terminou o que veio antes dela.
_POS_SEQUENCIA = re.compile(r"\b(?:depois|em\s+seguida|na\s+sequ[êe]ncia|ent[ãa]o|seguid[oa]s?\s+de)\b",
                            re.IGNORECASE)
_POS_APOS = re.compile(rf"(?:ap[óo]s|depois\s+de)\s*({_NUM})\s*{_UNID}\b", re.IGNORECASE)
_POS_MEIO = re.compile(r"\bmeio\b|\bmetade\b", re.IGNORECASE)
_POS_FIM = re.compile(r"\bfim\b|\bfinal\b|\b[úu]ltim[oa]s?\b|antes\s+d[ao]\s+(?:volta|desaquec|soltura)",
                      re.IGNORECASE)
_POS_INICIO = re.compile(r"in[íi]cio|come[çc]o|(?:ap[óo]s|depois\s+d)o\s+aquecimento", re.IGNORECASE)

# Rótulo curto (o que aparece no gráfico: "3× giro") pelo que o trecho descreve.
# A zona só é presumida para esforço explosivo — giro e força sem zona escrita
# seguem a zona da rodagem (é o que o texto pede: "antes de a FC sair de Z2").
# Força vem antes de giro: "marcha pesada 60 rpm" também cita rpm.
_ROTULOS = (
    (re.compile(r"abertura", re.IGNORECASE), "abertura", 4),
    (re.compile(r"sprint", re.IGNORECASE), "sprint", 5),
    (re.compile(r"acelera|arrancad", re.IGNORECASE), "aceleração", 5),
    (re.compile(r"\btiros?\b", re.IGNORECASE), "tiro", 5),
    (re.compile(r"for[çc]a|marcha\s+pesada|torque|cad[êe]ncia\s+baixa", re.IGNORECASE), "força", None),
    (re.compile(r"giro|drill|rpm|cad[êe]ncia\s+alta|spin", re.IGNORECASE), "giro", None),
    (re.compile(r"subida|rampa", re.IGNORECASE), "subida", None),
)

_NOTA_MAX = 80


def _rotulo_insercao(trecho: str, zona: int | None) -> tuple[str, int | None]:
    for padrao, rotulo, zona_padrao in _ROTULOS:
        if padrao.search(trecho):
            return rotulo, zona if zona is not None else zona_padrao
    return (f"Z{zona}" if zona else "bloco"), zona


def _nota_insercao(rotulo: str, resto: str) -> str:
    """O que o atleta lê no step do relógio: a qualificação escrita logo depois
    do "3 × 5 min", até a primeira vírgula ou até a recuperação. Quando ela não
    diz o que é ("6 acelerações de 10 s em pé" → "em pé"), o rótulo vai na frente."""
    trecho = re.split(rf"[,;—–]|\b{_NUM}\s*{_UNID}\b", resto, maxsplit=1)[0]
    trecho = re.sub(r"\s+(?:com|e|de|em|a|entre)\s*$", "", trecho.strip(" .:-")).strip()
    if trecho and _rotulo_insercao(trecho, None)[0] == rotulo:
        nota = re.sub(r"^(?:de|em|a)\s+", "", trecho)
    else:
        nota = f"{rotulo} {trecho}".strip()
    nota = nota[0].upper() + nota[1:]
    return nota if len(nota) <= _NOTA_MAX else nota[:_NOTA_MAX - 1].rstrip() + "…"


_AQUECIMENTO_IMPLICITO = re.compile(r"f[áa]cil|progressiv|solt", re.IGNORECASE)
_DUR_INICIAL = re.compile(rf"^\s*({_NUM})\s*{_UNID}\b", re.IGNORECASE)


def _duracao_inicial(trecho: str) -> int | None:
    """"45 min de base aeróbica…" → 2700: a frase que abre com a duração é um
    trecho da sessão narrada em ordem."""
    m = _DUR_INICIAL.search(trecho)
    return _segundos(m.group(1), m.group("unid")) if m else None


def _posicao(frase: str, antes_da_serie: str, decorrido_s: int | None,
             anterior_tem_insercao: bool) -> tuple[str, int | None]:
    """(posição, início em segundos desde o começo da SESSÃO).

    `decorrido_s` é quanto o texto já narrou antes desta frase ("20 min de
    aquecimento. 45 min de base aeróbica. Depois, …" → 65 min)."""
    m = _POS_APOS.search(antes_da_serie)
    if m and not re.search(_AQUECIMENTO, m.group(0), re.IGNORECASE):
        return "apos", _segundos(m.group(1), m.group("unid"))
    for padrao, nome in ((_POS_INICIO, "inicio"), (_POS_MEIO, "meio"), (_POS_FIM, "fim")):
        if padrao.search(frase):
            return nome, None
    if _POS_SEQUENCIA.search(antes_da_serie):
        if anterior_tem_insercao:
            return "seguinte", None
        proprio = _duracao_inicial(antes_da_serie) or 0     # "15 min fácil, depois 3×…"
        if decorrido_s or proprio:
            return "sequencia", (decorrido_s or 0) + proprio
    return "meio", None


def parse_continuo(descricao: str | None) -> dict | None:
    """Pontas e inserções de um treino CONTÍNUO (rodagem Z2, recuperação).

    Cada inserção traz séries, duração, zona (None = a da rodagem), recuperação
    entre elas (None = quem chama decide), cadência (piso, teto) quando o texto
    dá rpm, onde entra — "inicio"/"meio"/"fim"/"seguinte" (logo depois da
    inserção anterior) ou "apos"/"sequencia" com `inicio_s` contado do começo da
    sessão —, um rótulo curto e a nota que vai pro step do relógio.
    None quando o texto não diz nada além de "rodagem em Z2".
    """
    if not descricao or not descricao.strip():
        return None

    texto = _FIM_DA_PRESCRICAO.split(descricao)[0]
    frases = _frases(texto)

    # Duração com que cada frase abre. A primeira costuma ser a sessão inteira
    # ("90 min de rodagem em Z2 com aberturas…") — é a maior de todas, e não
    # conta como trecho narrado.
    duracoes = [_duracao_inicial(f) for f in frases]
    if duracoes and duracoes[0] and all(duracoes[0] > d for d in duracoes[1:] if d):
        duracoes[0] = None

    insercoes: list[dict] = []
    frases_com_insercao: set[int] = set()
    for i, frase in enumerate(frases):
        ocupado: list[tuple[int, int]] = []
        decorrido = sum(d for k, d in enumerate(duracoes[:i]) if d and k not in frases_com_insercao)
        for padrao in _SERIE_RES:
            for m in padrao.finditer(frase):
                if any(a < m.end() and m.start() < b for a, b in ocupado):
                    continue
                n = _contagem(m.group("n"))
                esforco_s = _segundos(m.group("dur"), m.group("unid"))
                # Uma inserção pode ser um bloco só ("um bloco de 2 min em Z4").
                if not (1 <= n <= _SERIES_MAX):
                    continue
                if not (_ESFORCO_MIN_S <= esforco_s <= _ESFORCO_MAX_S):
                    continue
                ocupado.append((m.start(), m.end()))

                resto = frase[m.end():]
                corte = re.search(_REC_PALAVRA, resto, re.IGNORECASE)
                qualificacao = resto[:corte.start()] if corte else resto
                # "6 acelerações de 10 s": a palavra que diz o que é está no match.
                rotulo, zona = _rotulo_insercao(m.group(0) + qualificacao,
                                                _primeira_zona(qualificacao))
                recuperacao_s, zona_recuperacao = _recuperacao(frases, i, resto)
                posicao, inicio_s = _posicao(frase, frase[:m.start()], decorrido,
                                             (i - 1) in frases_com_insercao or bool(insercoes and i in frases_com_insercao))
                insercoes.append({
                    "series": n,
                    "esforco_s": esforco_s,
                    "zona_esforco": zona,
                    "recuperacao_s": recuperacao_s,
                    "zona_recuperacao": zona_recuperacao,
                    "cadencia": _cadencia(qualificacao),
                    "posicao": posicao,
                    "inicio_s": inicio_s,
                    "rotulo": rotulo,
                    "nota": _nota_insercao(rotulo, qualificacao),
                })
                frases_com_insercao.add(i)

    aquecimento_s, zona_aquecimento = _ponta(frases, _AQUECIMENTO)
    if aquecimento_s is None:
        # "15 min de giro fácil de Z1 para Z2" abrindo a narração é o aquecimento,
        # mesmo sem a palavra.
        k = next((k for k, d in enumerate(duracoes) if d and k not in frases_com_insercao), None)
        if (k is not None and _PONTA_MIN_S <= duracoes[k] <= _PONTA_MAX_S
                and _primeira_zona(frases[k]) == 1 and _AQUECIMENTO_IMPLICITO.search(frases[k])):
            aquecimento_s, zona_aquecimento = duracoes[k], 1
    volta_calma_s, zona_volta_calma = _ponta(frases, _VOLTA_CALMA)
    if not insercoes and aquecimento_s is None and volta_calma_s is None:
        return None
    return {
        "aquecimento_s": aquecimento_s,
        "zona_aquecimento": zona_aquecimento,
        "volta_calma_s": volta_calma_s,
        "zona_volta_calma": zona_volta_calma,
        "insercoes": insercoes,
    }


# ── Treino escrito etapa por etapa, com os watts ─────────────────────────────
#
# Quando o atleta traz o treino pronto ("Aquecimento Z2 20 min 180–210 W /
# Limiar Z4 10 min 301–310 W / Recuperação 5 min 140–160 W …"), os watts dele são
# a prescrição — não a faixa da zona calculada do FTP. A Z4 do atleta (91–105% do
# FTP) dava 288–333 W no relógio para um bloco pedido a 301–310 W.
#
# Aqui o texto vira a sequência literal da sessão: cada trecho com duração é uma
# etapa, na ordem escrita, com os watts escritos. Só vale quando o texto É a sessão
# inteira (soma das etapas = duração do dia) e traz watts — a descrição da IA
# ("90 min em Z2 com 3×5 min de giro no meio") continua nos parsers acima.

# "(301–310 W)", "180-210W", "301 a 310 W", "250 W". Mínimo de 2 dígitos: "10 W"
# não é potência de pedal.
_WATTS_FAIXA = re.compile(r"(\d{2,4})\s*(?:W\s*)?(?:[-–—]|\ba\b|\baté\b)\s*(\d{2,4})\s*W\b", re.IGNORECASE)
_WATTS_UNICO = re.compile(r"(\d{2,4})\s*W\b", re.IGNORECASE)
_DURACAO = re.compile(rf"\b({_NUM})\s*{_UNID}\b", re.IGNORECASE)
_TOTAL = re.compile(r"\btotal\b", re.IGNORECASE)
_ENTRE = re.compile(r"\bentre\b", re.IGNORECASE)
_REC_PALAVRA_RE = re.compile(_REC_PALAVRA, re.IGNORECASE)
# Etapa que não bate com a duração do dia por mais que isto não é a sessão
# inteira — é uma descrição que cita só parte dela.
_ETAPAS_TOLERANCIA_S = 120
_ETAPA_MIN_S, _ETAPA_MAX_S = 10, 6 * 3600


def _watts(trecho: str) -> tuple[int, int] | None:
    """Faixa de watts escrita no trecho, exatamente como escrita."""
    if m := _WATTS_FAIXA.search(trecho):
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
    elif m := _WATTS_UNICO.search(trecho):
        lo = hi = int(m.group(1))
    else:
        return None
    return (lo, hi) if 30 <= lo <= hi <= 2500 else None


def _fase_da_etapa(trecho: str) -> str:
    # "Desaquecimento" contém "aquecimento": a volta à calma é checada antes.
    if re.search(_VOLTA_CALMA, trecho, re.IGNORECASE):
        return "cooldown"
    if re.search(_AQUECIMENTO, trecho, re.IGNORECASE):
        return "warmup"
    if _REC_PALAVRA_RE.search(trecho):
        return "recovery"
    return "interval"


def _etapa(fase: str, duracao_s: int, trecho: str) -> dict:
    return {"fase": fase, "duracao_s": duracao_s, "zona": _primeira_zona(trecho),
            "watts": _watts(trecho), "cadencia": _cadencia(trecho)}


def _serie_da_frase(frase: str) -> dict | None:
    """'3 blocos de 10 min (301–310 W) com 5 min de recuperação (140–160 W) entre
    eles' → série com o esforço e a recuperação, cada um com os seus watts.
    None se a frase não é exatamente isso."""
    for padrao in _SERIE_RES:
        m = padrao.search(frase)
        if not m:
            continue
        n = _contagem(m.group("n"))
        esforco_s = _segundos(m.group("dur"), m.group("unid"))
        resto = frase[m.end():]
        corte = _REC_PALAVRA_RE.search(resto)
        if not corte:
            return None
        # A recuperação é a ÚNICA outra duração da frase; o que vem antes dela é
        # a qualificação do bloco (watts, cadência), o que vem depois é dela.
        duracoes = list(_DURACAO.finditer(resto))
        if len(duracoes) != 1 or _DURACAO.search(frase[:m.start()]):
            return None
        d = duracoes[0]
        recuperacao_s = _segundos(d.group(1), d.group("unid"))
        esforco_txt = frase[:m.start()] + resto[:min(corte.start(), d.start())]
        rec_txt = resto[min(corte.start(), d.start()):]
        if not (1 <= n <= _SERIES_MAX and _ESFORCO_MIN_S <= esforco_s <= _ESFORCO_MAX_S
                and _RECUP_MIN_S <= recuperacao_s <= _RECUP_MAX_S):
            return None
        return {
            "fase": "serie",
            "series": n,
            # "com 5 min de recuperação entre eles": a pausa fica ENTRE os blocos —
            # depois do último já vem a etapa seguinte.
            "so_entre": bool(_ENTRE.search(rec_txt)),
            "esforco": _etapa("interval", esforco_s, esforco_txt),
            "recuperacao": _etapa("recovery", recuperacao_s, rec_txt),
        }
    return None


def _duracao_etapa(e: dict) -> int:
    if e["fase"] != "serie":
        return e["duracao_s"]
    n_rec = e["series"] - 1 if e["so_entre"] else e["series"]
    return e["series"] * e["esforco"]["duracao_s"] + n_rec * e["recuperacao"]["duracao_s"]


def parse_etapas(descricao: str | None, duracao_min: int | None = None) -> list[dict] | None:
    """Sequência literal de etapas do treino, com os watts escritos pelo atleta.

    Cada item é uma etapa ({fase, duracao_s, zona, watts, cadencia}; `zona`/`watts`
    None quando o texto não diz) ou uma série ({fase: "serie", series, so_entre,
    esforco, recuperacao}). None quando o texto não é a sessão inteira em
    etapas com watts — aí valem parse_prescricao/parse_continuo.
    """
    if not descricao or not descricao.strip():
        return None
    texto = _FIM_DA_PRESCRICAO.split(descricao)[0]
    etapas: list[dict] = []
    for frase in _frases(texto):
        if _TOTAL.search(frase):
            continue
        duracoes = list(_DURACAO.finditer(frase))
        if not duracoes:
            # Cabeçalho ("Etapa Duração Potência") ou observação. Watts soltos sem
            # duração são um alvo que não dá para pôr no tempo: não é sequência.
            if _watts(frase):
                return None
            continue
        if any(p.search(frase) for p in _SERIE_RES):
            serie = _serie_da_frase(frase)
            if not serie:
                return None
            etapas.append(serie)
            continue
        if len(duracoes) != 1:
            return None
        segundos = _segundos(duracoes[0].group(1), duracoes[0].group("unid"))
        if not (_ETAPA_MIN_S <= segundos <= _ETAPA_MAX_S):
            return None
        etapas.append(_etapa(_fase_da_etapa(frase), segundos, frase))

    if len(etapas) < 2:
        return None
    watts = [e["watts"] for e in etapas if e["fase"] != "serie"]
    watts += [e[k]["watts"] for e in etapas if e["fase"] == "serie" for k in ("esforco", "recuperacao")]
    if not any(watts):
        return None
    total_s = sum(_duracao_etapa(e) for e in etapas)
    if duracao_min and abs(total_s - int(duracao_min) * 60) > _ETAPAS_TOLERANCIA_S:
        return None
    return etapas
