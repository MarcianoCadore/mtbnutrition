"""Configurações por usuário: horários de refeição e zonas de FC, armazenados no
doc do usuário em db.users (campos 'horarios' e 'zonas').

Ajustes de fuga do plano (coleção db.ajustes_dia) são escopados por user_id
usando o filtro {"user_id": user_id, "data": data}.
"""
import logging
import re

from app.services.mongo_service import get_db
from app.services.nutricao_service import DEFAULT_HORARIOS
from app.utils import hoje_local

logger = logging.getLogger(__name__)

_RE_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

DEFAULT_FTP = 200  # watts — substituído pelo valor real do usuário

# 7 zonas de potência baseadas no modelo Coggan (% do FTP)
_ZONAS_POT_PCT = [
    (1, 0.00, 0.55, "Recuperação ativa"),
    (2, 0.56, 0.75, "Resistência"),
    (3, 0.76, 0.90, "Tempo/Ritmo"),
    (4, 0.91, 1.05, "Limiar"),
    (5, 1.06, 1.20, "VO₂Máx"),
    (6, 1.21, 1.50, "Anaeróbico"),
    (7, 1.51, 9.99, "Neuromuscular"),
]


_PCT_POR_ZONA = {z: (lo, hi) for z, lo, hi, _ in _ZONAS_POT_PCT}

# Piso PRESCRITÍVEL de qualquer zona, em fração do FTP. A banda da Z1 começa em
# 0% (é uma faixa de *classificação*: tudo abaixo de 55% do FTP é Z1), mas
# ninguém pedala a 0 W — abaixo de ~45% do FTP não há estímulo de recuperação
# ativa, é só girar a perna. Sem esse piso o meio da Z1 daria 27,5% do FTP e um
# treino de recuperação sairia com as pontas (rampas) valendo o DOBRO do miolo.
PISO_UTIL_PCT = 0.45


def calc_zonas_potencia(ftp: int) -> list[dict]:
    """Calcula as 7 zonas de potência (watts) a partir do FTP."""
    zonas = []
    for zona, pct_min, pct_max, nome in _ZONAS_POT_PCT:
        min_w = round(ftp * pct_min) if pct_min > 0 else 0
        max_w = round(ftp * pct_max) if pct_max < 9 else 9999
        zonas.append({"zona": zona, "min": min_w, "max": max_w, "nome": nome})
    return zonas


def faixa_util_pct(zona: int) -> tuple[float, float]:
    """Faixa da zona realmente PRESCRITÍVEL, em fração do FTP.

    Igual à banda nominal para Z2+; na Z1 o fundo sobe para `PISO_UTIL_PCT`.
    Use isto (e não `_ZONAS_POT_PCT`) sempre que for gerar potência-alvo de um
    bloco de treino — classificar um treino executado é outra coisa.
    """
    lo, hi = _PCT_POR_ZONA.get(zona, (PISO_UTIL_PCT, 0.60))
    return max(lo, min(PISO_UTIL_PCT, hi)), hi


def faixa_util_watts(zona: int, min_w: int, max_w: int) -> tuple[int, int]:
    """Mesma faixa útil de `faixa_util_pct`, em watts, a partir da faixa nominal
    do atleta (o topo da zona já é `pct_max × FTP`, então dá para recuperar o FTP)."""
    _, hi_pct = _PCT_POR_ZONA.get(zona, (0.0, 0.0))
    if not max_w or not 0 < hi_pct < 9:      # zona desconhecida ou aberta (Z7)
        return min_w, max_w
    util_lo, _ = faixa_util_pct(zona)
    return max(min_w, round(max_w / hi_pct * util_lo)), max_w


# Zonas de FC padrão calibradas com FC máx 185 e LTHR 165 (89% de 185).
DEFAULT_ZONAS = {
    "fc_max": 185,
    "limiar": 165,
    "zonas": [
        {"zona": 1, "min": 120, "max": 141},
        {"zona": 2, "min": 142, "max": 154},
        {"zona": 3, "min": 155, "max": 161},
        {"zona": 4, "min": 162, "max": 172},
        {"zona": 5, "min": 173, "max": 185},
    ],
}

# Ordem natural das refeições no dia (chave -> rótulo amigável).
ORDEM_REFEICOES = [
    ("cafe", "Café da manhã"),
    ("lanche_manha", "Lanche da manhã"),
    ("almoco", "Almoço"),
    ("lanche_tarde", "Lanche da tarde"),
    ("jantar", "Jantar"),
]


def _para_min(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _validar_ordem(cfg: dict) -> None:
    """Garante café < almoço < lanche < jantar (pega confusão de manhã/noite,
    ex.: jantar marcado às 09:00 em vez de 21:00)."""
    prev_min = prev_nome = prev_hora = None
    for chave, nome in ORDEM_REFEICOES:
        atual = _para_min(cfg[chave])
        if prev_min is not None and atual <= prev_min:
            raise ValueError(
                f"{nome} ({cfg[chave]}) precisa ser depois de {prev_nome} ({prev_hora}). "
                f"Confira se não trocou manhã por noite (ex.: 09:00 em vez de 21:00)."
            )
        prev_min, prev_nome, prev_hora = atual, nome, cfg[chave]


# ── Horários das refeições (por usuário) ─────────────────────────────────────

async def get_horarios(user_id: str) -> dict:
    """Horários das refeições do usuário (ou os padrões se não configurado)."""
    from app.services.user_service import get_por_id
    user = await get_por_id(user_id)
    if user and user.get("horarios"):
        return {**DEFAULT_HORARIOS, **user["horarios"]}
    return dict(DEFAULT_HORARIOS)


async def salvar_horarios(user_id: str, cfg: dict) -> dict:
    """Valida e salva os horários (HH:MM) no doc do usuário. Ignora chaves desconhecidas."""
    from app.services.user_service import atualizar_usuario
    limpo = {}
    for k in DEFAULT_HORARIOS:
        v = (cfg.get(k) or "").strip()
        if v and not _RE_HORA.match(v):
            raise ValueError(f"Horário inválido para '{k}': {v} (use HH:MM)")
        if v:
            limpo[k] = v
    # valida a ordem do dia já com os defaults aplicados (campos não enviados)
    _validar_ordem({**DEFAULT_HORARIOS, **limpo})
    horarios_completos = {**DEFAULT_HORARIOS, **limpo}
    await atualizar_usuario(user_id, {"horarios": horarios_completos})
    return horarios_completos


# ── Zonas de frequência cardíaca (por usuário) ────────────────────────────────

async def get_zonas(user_id: str) -> dict:
    """Zonas de FC do usuário (ou os padrões se não configurado)."""
    from app.services.user_service import get_por_id
    user = await get_por_id(user_id)
    if user and user.get("zonas"):
        return user["zonas"]
    return {k: v for k, v in DEFAULT_ZONAS.items()}


def _validar_zonas(data: dict) -> dict:
    """Valida e normaliza as 5 zonas + fc_max/limiar. Levanta ValueError."""
    zonas_in = data.get("zonas") or []
    if len(zonas_in) != 5:
        raise ValueError("São necessárias exatamente 5 zonas (Z1 a Z5).")

    zonas = []
    prev_max = None
    for i, z in enumerate(sorted(zonas_in, key=lambda x: int(x.get("zona", 0))), start=1):
        try:
            mn = int(z["min"])
            mx = int(z["max"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Zona {i}: informe min e max em bpm (números inteiros).")
        if not (60 <= mn < mx <= 230):
            raise ValueError(f"Zona {i}: faixa inválida ({mn}-{mx}). Use 60–230 bpm com min < max.")
        if prev_max is not None:
            if mn < prev_max:
                raise ValueError(f"Zona {i} ({mn}) deve começar a partir do fim da zona anterior ({prev_max}).")
            if mn > prev_max + 1:
                mn = prev_max + 1  # preenche gap: garante zonas contínuas sem bpm órfão
        prev_max = mx
        zonas.append({"zona": i, "min": mn, "max": mx})

    fc_max = data.get("fc_max")
    limiar = data.get("limiar")
    try:
        fc_max = int(fc_max) if fc_max not in (None, "") else zonas[-1]["max"]
        limiar = int(limiar) if limiar not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("FC máxima e limiar devem ser números inteiros.")

    metodo = str(data.get("metodo") or "fcmax")
    if metodo not in ("fcmax", "ll"):
        metodo = "fcmax"
    return {"fc_max": fc_max, "limiar": limiar, "metodo": metodo, "zonas": zonas}


async def salvar_zonas(user_id: str, data: dict) -> dict:
    """Valida e persiste as zonas de FC no doc do usuário."""
    from app.services.user_service import atualizar_usuario
    limpo = _validar_zonas(data)
    await atualizar_usuario(user_id, {"zonas": limpo})
    return limpo


async def zonas_bpm_map(user_id: str) -> dict:
    """Mapa {numero_da_zona: {'min': bpm, 'max': bpm}} para montar os workouts."""
    cfg = await get_zonas(user_id)
    return {int(z["zona"]): {"min": int(z["min"]), "max": int(z["max"])} for z in cfg["zonas"]}


# ── FTP e zonas de potência (por usuário) ────────────────────────────────────

async def get_ftp(user_id: str) -> tuple[int | None, str]:
    """FTP (watts) e modo de uso de potência. Retorna (None, 'indoor') se não configurado."""
    from app.services.user_service import get_por_id
    user = await get_por_id(user_id) or {}
    ftp = int(user.get("ftp") or 0) or None
    modo = user.get("potencia_modo") or "indoor"
    return ftp, modo


# ── onde o atleta tem POTENCIÔMETRO ──────────────────────────────────────────
#
# "Indoor" nunca foi a pergunta certa. O que decide se um treino pode levar alvo
# em watts é existir MEDIDOR na bike daquele dia — não o treino ser dentro de
# casa. Um rolo de equilíbrio é indoor e não mede nada; uma bike de rua com
# medidor mede na trilha. O caso que motivou isto: medidor só no rolo
# interativo, nenhum na MTB, e às vezes um treino indoor no rolo de equilíbrio.
#
# Os valores gravados em `potencia_modo` continuam os mesmos (nada de migração):
# o que mudou foi o significado de "indoor", que hoje quer dizer "só na bike com
# medidor", e não mais "nos treinos de qualidade".
MODOS_ALVO = ("indoor", "sempre", "ambos", "nunca")
MODO_ALVO_PADRAO = "indoor"

# Ordem em que os treinos ganham a bike com medidor quando o atleta faz só
# alguns na semana: o watt muda muito mais uma sessão de VO2máx que um Z2.
PRIORIDADE_COM_POTENCIA = (
    "TESTE_FTP", "VO2MAX", "TIROS", "TEMPO", "FORCA", "Z2_LONGO", "RECUPERACAO",
)

# Sessões que não são pedal não entram na conta.
_SEM_BIKE = {"ACADEMIA", "DESCANSO"}


def treinos_com_potenciometro(user: dict | None) -> int | None:
    """Quantos treinos por semana o atleta faz na bike que TEM medidor.

    None = nunca configurou. Nesse caso o app mantém o comportamento antigo
    (alvo de watts pelo tipo do treino), para não mudar a semana de quem já
    estava rodando feliz.
    """
    cfg = (user or {}).get("potenciometro") or {}
    n = cfg.get("treinos_semana")
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        return None
    return max(0, min(int(n), 7))


def tem_potenciometro(treino: dict | None) -> bool | None:
    """O dia foi marcado como "com medidor"? None = não marcado.

    Lê `com_potencia` e aceita o antigo `indoor` dos treinos gravados antes da
    troca de eixo — os dois querem dizer "este dia leva alvo em watts".
    """
    t = treino or {}
    for chave in ("com_potencia", "indoor"):
        if t.get(chave) is not None:
            return bool(t[chave])
    return None


def marcar_treinos_com_potencia(treinos: list[dict], quantos: int) -> list[dict]:
    """Marca `com_potencia` nos `quantos` treinos que vão para a bike com medidor.

    Os demais ficam explicitamente em False: sem isso o envio ao Garmin cairia
    de volta na heurística por tipo e mandaria watts num dia de MTB.
    """
    candidatos = [
        t for t in treinos
        if (t.get("tipo") or "DESCANSO").upper() not in _SEM_BIKE
        and t.get("origem") != "extra"
    ]
    ordem = {tipo: i for i, tipo in enumerate(PRIORIDADE_COM_POTENCIA)}
    escolhidos = sorted(
        candidatos,
        key=lambda t: (ordem.get((t.get("tipo") or "").upper(), 99), t.get("data") or ""),
    )[:max(0, quantos)]
    ids = {id(t) for t in escolhidos}
    for t in candidatos:
        t["com_potencia"] = id(t) in ids
    return treinos


def _modo_valido(modo: str | None) -> str:
    return modo if modo in MODOS_ALVO else MODO_ALVO_PADRAO


async def salvar_modo_potencia(user_id: str, modo: str,
                               treinos_semana: int | None = None) -> dict:
    """Salva o alvo enviado ao Garmin e quantos treinos vão na bike com medidor.

    Vive separado de `salvar_ftp` porque são decisões diferentes: o FTP é um
    número medido, o alvo é uma preferência de como treinar. No portal cada um
    tem seu card — salvar um não pode reescrever o outro, e nada aqui encosta no
    valor do FTP.

    `treinos_semana=None` apaga a configuração e devolve o app ao comportamento
    antigo (alvo pelo tipo do treino).
    """
    from app.services.user_service import atualizar_usuario
    modo = _modo_valido(modo)
    campos: dict = {"potencia_modo": modo}
    if treinos_semana is None:
        campos["potenciometro"] = None
    else:
        campos["potenciometro"] = {"treinos_semana": max(0, min(int(treinos_semana), 7))}
    await atualizar_usuario(user_id, campos)
    return {"potencia_modo": modo,
            "treinos_semana": (campos["potenciometro"] or {}).get("treinos_semana")}


async def salvar_ftp(user_id: str, ftp: int, modo: str | None = None,
                     origem: str = "teste") -> dict:
    """Salva o FTP. Retorna as zonas calculadas.

    `modo` é opcional: sem ele o alvo já escolhido pelo atleta é preservado (e
    quem nunca escolheu fica no padrão). Assim salvar um FTP novo — na mão, por
    print ou pelo eFTP — nunca muda a métrica que vai para o relógio.

    modo:
      "indoor"  — alvos de watts só em VO2MAX/TIROS/TEMPO/FORCA (feitos no rolo)
      "sempre"  — todos os workouts com watts (medidor na bike de rua/MTB também)
      "ambos"   — watts E FC no mesmo step (alvo duplo): o relógio mostra as duas
                  faixas e o atleta segue a métrica que tiver no dia
      "nunca"   — FTP salvo só para análise; workouts usam apenas FC

    origem="estimado" é o eFTP calculado da curva de potência. Ele NÃO conta
    como teste: `ultimo_teste_ftp` continua apontando para o último teste de
    verdade, senão o alerta de "hora de testar seu FTP" nunca mais dispararia
    para quem só recebe estimativas.
    """
    from app.services.user_service import atualizar_usuario
    from datetime import date
    if not (50 <= ftp <= 700):
        raise ValueError(f"FTP inválido: {ftp}W. Use um valor entre 50 e 700W.")
    if modo is None:
        _, modo = await get_ftp(user_id)
    modo = _modo_valido(modo)
    campos = {"ftp": ftp, "potencia_modo": modo, "ftp_origem": origem}
    if origem != "estimado":
        campos["ultimo_teste_ftp"] = date.today().isoformat()
    await atualizar_usuario(user_id, campos)

    # Série histórica para a tela de evolução — o perfil só guarda o valor
    # atual, e "meu FTP subiu de 250 para 268" é o argumento de renovação.
    try:
        from app.services.evolucao_service import registrar_ftp
        await registrar_ftp(user_id, ftp, origem)
    except Exception as exc:
        logger.warning("histórico de FTP não registrado para %s: %s", user_id, exc)

    # Os watts da legenda dos treinos já montados acompanham o FTP novo.
    try:
        from app.services.plano_semana_service import atualizar_legenda_futura
        await atualizar_legenda_futura(user_id)
    except Exception as exc:
        logger.warning("legenda de alvos não atualizada para %s: %s", user_id, exc)

    return {"ftp": ftp, "potencia_modo": modo, "zonas": calc_zonas_potencia(ftp)}


async def dias_desde_ultimo_ftp(user_id: str) -> int | None:
    """Retorna quantos dias se passaram desde o último teste de FTP.

    Lê `ultimo_teste_ftp` do documento do usuário. Se nunca testou, retorna None.
    Também inspeciona as semanas registradas buscando TESTE_FTP concluído.
    """
    from app.services.user_service import get_por_id
    from app.services.mongo_service import get_db
    from datetime import date

    user = await get_por_id(user_id) or {}
    data_str = user.get("ultimo_teste_ftp")

    # Fallback: procura TESTE_FTP mais recente nas semanas registradas
    if not data_str:
        db = get_db()
        doc = await db.semanas.find_one(
            {"user_id": user_id, "treinos.tipo": "TESTE_FTP"},
            sort=[("semana_inicio", -1)],
        )
        if doc:
            datas_ftp = [
                t["data"] for t in doc.get("treinos", [])
                if t.get("tipo") == "TESTE_FTP" and t.get("data")
            ]
            if datas_ftp:
                data_str = max(datas_ftp)

    if not data_str:
        return None
    try:
        ultimo = date.fromisoformat(data_str)
        return (hoje_local() - ultimo).days
    except ValueError:
        return None


async def get_zonas_potencia(user_id: str) -> dict | None:
    """FTP + modo + 7 zonas de potência. Retorna None se FTP não configurado."""
    ftp, modo = await get_ftp(user_id)
    if not ftp:
        return None
    return {"ftp": ftp, "potencia_modo": modo, "zonas": calc_zonas_potencia(ftp)}


async def zonas_watts_map(user_id: str) -> dict | None:
    """Mapa {zona: {'min': w, 'max': w, 'nome': str}} para workouts Garmin. None se FTP não configurado."""
    zp = await get_zonas_potencia(user_id)
    if not zp:
        return None
    return {z["zona"]: {"min": z["min"], "max": z["max"], "nome": z["nome"]} for z in zp["zonas"]}


# ── Ajustes de "fuga" do plano (o que comi fora, por dia) ─────────────────────
# A partir da Fase 1 multiusuário, escopados por {"user_id": user_id, "data": data}.

async def extras_do_dia(user_id: str, data: str) -> list:
    """Lista de itens comidos fora do plano numa data (ISO YYYY-MM-DD)."""
    db = get_db()
    doc = await db.ajustes_dia.find_one({"user_id": user_id, "data": data})
    return (doc or {}).get("extras", [])


async def adicionar_extra_dia(user_id: str, data: str, extra: dict) -> list:
    """Acrescenta um item comido fora do plano ao dia. Retorna a lista atualizada."""
    item = {
        "resumo": str(extra.get("resumo", "")).strip() or "Alimento fora do plano",
        "kcal": max(0, int(extra.get("kcal", 0))),
        "proteina_g": round(float(extra.get("proteina_g", 0)), 1),
    }
    db = get_db()
    await db.ajustes_dia.update_one(
        {"user_id": user_id, "data": data},
        {"$push": {"extras": item}, "$set": {"user_id": user_id, "data": data}},
        upsert=True,
    )
    return await extras_do_dia(user_id, data)


async def remover_ajuste_dia(user_id: str, data: str) -> None:
    """Remove todos os ajustes (extras) de um dia — volta ao plano original."""
    db = get_db()
    await db.ajustes_dia.delete_one({"user_id": user_id, "data": data})


async def adicionar_corte_dia(user_id: str, data: str, kcal: float) -> None:
    """Acumula kcal de corte de carboidrato no dia (débito de fuga).
    Usa $inc para somar ao valor existente (múltiplas fugas acumulam corretamente)."""
    db = get_db()
    await db.ajustes_dia.update_one(
        {"user_id": user_id, "data": data},
        {"$inc": {"corte_kcal": int(round(kcal))}, "$set": {"user_id": user_id, "data": data}},
        upsert=True,
    )


async def corte_do_dia(user_id: str, data: str) -> int | None:
    """Retorna o corte de kcal de carboidrato registrado para o dia.

    Semântica especial para retrocompatibilidade com docs legados:
    - Doc sem 'corte_kcal' MAS com 'extras' → retorna None (sinaliza: use o
      fallback de somar extras em plano_para_tipo).
    - Doc com 'corte_kcal' explícito → retorna o valor (pode ser 0).
    - Sem doc → retorna None (idem: fallback de extras).
    """
    db = get_db()
    doc = await db.ajustes_dia.find_one({"user_id": user_id, "data": data})
    if doc is None:
        return None
    if "corte_kcal" not in doc:
        # doc legado: tem extras mas não tem corte_kcal — sinaliza para o caller
        # usar o fallback de somar as kcal dos extras em plano_para_tipo.
        return None
    return int(doc["corte_kcal"])


async def ajuste_do_dia(user_id: str, data: str) -> dict:
    """Lê extras e corte_kcal numa única consulta ao banco.
    Útil para callers que precisam dos dois campos (reduz round-trips)."""
    db = get_db()
    doc = await db.ajustes_dia.find_one({"user_id": user_id, "data": data}) or {}
    corte = doc.get("corte_kcal")
    return {
        "extras": doc.get("extras", []),
        # None = sem corte explícito (doc legado ou inexistente) → usar fallback
        "corte_kcal": int(corte) if corte is not None else None,
    }


# ── Overrides pessoais do cardápio (ajuste permanente via chat) ──────────────
# Coleção db.overrides_cardapio, escopada por user_id. Cada doc fixa a
# quantidade (em porções) de um alimento ou categoria, opcionalmente só numa
# refeição específica — substitui a quantidade que o cardápio fixo escolheria.

async def overrides_cardapio(user_id: str) -> list:
    """Lista os overrides de cardápio ativos do usuário."""
    db = get_db()
    cursor = db.overrides_cardapio.find({"user_id": user_id}, {"_id": 0})
    return [doc async for doc in cursor]


async def definir_override_cardapio(
    user_id: str, escopo: str, chave: str, porcoes: float, refeicao: str | None = None
) -> dict:
    """Cria ou atualiza (upsert) o override de quantidade de um alimento/categoria
    para o usuário. Retorna o doc salvo."""
    from datetime import datetime, timezone

    agora = datetime.now(timezone.utc)
    filtro = {"user_id": user_id, "escopo": escopo, "chave": chave, "refeicao": refeicao}
    db = get_db()
    await db.overrides_cardapio.update_one(
        filtro,
        {
            "$set": {**filtro, "porcoes": float(porcoes), "origem": "chat", "atualizado_em": agora},
            "$setOnInsert": {"criado_em": agora},
        },
        upsert=True,
    )
    return await db.overrides_cardapio.find_one(filtro, {"_id": 0})


async def remover_override_cardapio(
    user_id: str, escopo: str, chave: str, refeicao: str | None = None
) -> None:
    """Remove um override de cardápio do usuário — volta ao valor padrão do menu fixo."""
    db = get_db()
    await db.overrides_cardapio.delete_one(
        {"user_id": user_id, "escopo": escopo, "chave": chave, "refeicao": refeicao}
    )


# ── Histórico do chat de ajuste do cardápio ──────────────────────────────────
# Um doc por usuário em db.chat_nutricao, com a lista de mensagens (mantém só
# as últimas _MAX_MENSAGENS_CHAT pra não crescer sem limite nem inflar o
# prompt da IA).

_MAX_MENSAGENS_CHAT = 30


async def historico_chat_nutricao(user_id: str) -> list:
    """Mensagens da conversa de ajuste do cardápio do usuário (mais antiga primeiro)."""
    db = get_db()
    doc = await db.chat_nutricao.find_one({"user_id": user_id})
    return (doc or {}).get("mensagens", [])


async def adicionar_mensagem_chat(user_id: str, role: str, texto: str) -> list:
    """Acrescenta uma mensagem ao histórico (role: 'user' ou 'assistente') e
    devolve o histórico atualizado, já truncado nas últimas _MAX_MENSAGENS_CHAT."""
    from datetime import datetime, timezone

    msg = {"role": role, "texto": texto, "criado_em": datetime.now(timezone.utc)}
    db = get_db()
    await db.chat_nutricao.update_one(
        {"user_id": user_id},
        {"$push": {"mensagens": msg}, "$set": {"user_id": user_id}},
        upsert=True,
    )
    historico = await historico_chat_nutricao(user_id)
    if len(historico) > _MAX_MENSAGENS_CHAT:
        historico = historico[-_MAX_MENSAGENS_CHAT:]
        await db.chat_nutricao.update_one(
            {"user_id": user_id}, {"$set": {"mensagens": historico}}
        )
    return historico


async def limpar_chat_nutricao(user_id: str) -> None:
    """Apaga o histórico da conversa de ajuste do cardápio do usuário."""
    db = get_db()
    await db.chat_nutricao.delete_one({"user_id": user_id})
