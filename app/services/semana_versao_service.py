"""Versões da semana: histórico para desfazer e carimbo contra escrita concorrente.

Em 01/11/2026 três agentes mexeram na mesma semana em sete minutos. O chat pôs
Força/Big gear na sexta a pedido do atleta, o `/semana` do Claude Code salvou um
plano inteiro por cima sem saber disso, e quando o atleta pediu ao chat para
"desfazer", o modelo recriou a semana de memória — com um longão de 4h a mais no
domingo. A versão boa só voltou garimpando log do servidor.

Duas travas saem daqui:

- `guardar_versao` tira uma foto do documento ANTES de cada escrita no plano.
  `restaurar_versao_anterior` volta para a foto — o desfazer passa a ser uma
  cópia do que estava salvo, nunca uma reconstrução pelo modelo.
- `marcar_versao` troca o `atualizado_em` da semana. É o carimbo que o portal
  (`base_versao`) e o `semana_claude.py salvar` comparam para recusar gravar por
  cima de algo que mudou depois que eles leram a semana.

Uma mensagem do chat que mexe em sete dias é UMA alteração para o atleta: as
escritas feitas dentro do mesmo `lote()` compartilham uma foto só.
"""
import contextlib
import contextvars
import logging
import uuid
from datetime import datetime, timezone

from app.services.mongo_service import get_db

logger = logging.getLogger(__name__)

# Quantas fotos guardar por semana de cada atleta.
_MAX_VERSOES = 30

# O que define o plano do dia. Foto que não muda nenhum destes não é um passo
# de desfazer.
_CAMPOS_PLANO = ("tipo", "duracao_min", "descricao", "academia", "cadencia_rpm",
                 "periodo", "com_potencia")

# Foto tirada pelo próprio desfazer: serve para recuperar à mão, mas não entra na
# pilha — senão "desfazer" duas vezes voltaria ao ponto de partida em vez de
# recuar mais um passo.
ORIGEM_DESFAZER = "desfazer"

_lote: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar(
    "semana_versao_lote", default=None)


def agora_versao() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextlib.contextmanager
def lote(origem: str):
    """Agrupa as escritas de uma ação numa foto só.

    Aninhado não abre lote novo: `mover_treino` grava dois dias, mas dentro de
    uma mensagem do chat o lote é o da mensagem.
    """
    if _lote.get() is not None:
        yield
        return
    token = _lote.set((uuid.uuid4().hex, origem))
    try:
        yield
    finally:
        _lote.reset(token)


async def guardar_versao(user_id: str, semana_inicio: str, origem: str | None = None,
                         db=None) -> bool:
    """Guarda o documento atual da semana antes de uma escrita.

    Devolve True se tirou a foto. Semana inexistente não tem o que guardar, e
    a segunda escrita do mesmo lote reaproveita a foto da primeira.
    """
    db = db if db is not None else get_db()
    doc = await db.semanas.find_one({"semana_inicio": semana_inicio, "user_id": user_id})
    if not doc:
        return False

    atual = _lote.get()
    lote_id, origem_lote = atual if atual else (None, None)
    origem = origem or origem_lote or "edicao"
    if lote_id:
        ja = await db.semanas_versoes.find_one(
            {"user_id": user_id, "semana_inicio": semana_inicio, "lote": lote_id})
        if ja:
            return False

    doc = dict(doc)
    doc.pop("_id", None)
    await db.semanas_versoes.insert_one({
        "user_id": user_id,
        "semana_inicio": semana_inicio,
        "origem": origem,
        "lote": lote_id,
        "criado_em": agora_versao(),
        "usada": False,
        "doc": doc,
    })

    velhas = [v["_id"] async for v in db.semanas_versoes.find(
        {"user_id": user_id, "semana_inicio": semana_inicio},
        {"_id": 1}).sort("criado_em", -1).skip(_MAX_VERSOES)]
    if velhas:
        await db.semanas_versoes.delete_many({"_id": {"$in": velhas}})
    return True


async def marcar_versao(user_id: str, semana_inicio: str, db=None) -> str:
    """Troca o carimbo `atualizado_em` da semana e devolve o novo."""
    db = db if db is not None else get_db()
    versao = agora_versao()
    await db.semanas.update_one(
        {"semana_inicio": semana_inicio, "user_id": user_id},
        {"$set": {"atualizado_em": versao}},
    )
    return versao


def _plano_restauracao(foto: dict, atual: dict) -> tuple[list, list, list]:
    """Monta os treinos que a foto devolve, sem desfazer o que não é do plano.

    Devolve (treinos, garmin_ids_cancelar, datas_que_mudam).
    """
    atuais = {t.get("data"): t for t in atual.get("treinos", []) if t.get("origem") != "extra"}
    treinos, cancelar, mudam = [], [], []
    for t in foto.get("treinos", []):
        if t.get("origem") == "extra":
            continue
        agora_dia = atuais.get(t.get("data")) or {}
        if agora_dia.get("resultado"):
            treinos.append(agora_dia)
            continue
        novo = dict(t)
        if agora_dia.get("execucao") is not None:
            novo["execucao"] = agora_dia["execucao"]
        gid_atual = agora_dia.get("garmin_workout_id")
        if novo.get("garmin_workout_id") != gid_atual:
            novo["garmin_workout_id"] = None
            if gid_atual:
                cancelar.append(gid_atual)
        if any(novo.get(c) != agora_dia.get(c) for c in _CAMPOS_PLANO):
            mudam.append(novo.get("data"))
        treinos.append(novo)

    # Dia que existe agora e não existia na foto: só fica se tiver resultado.
    datas_foto = {t.get("data") for t in treinos}
    for data, t in atuais.items():
        if data in datas_foto:
            continue
        if t.get("resultado"):
            treinos.append(t)
        else:
            mudam.append(data)
            if t.get("garmin_workout_id"):
                cancelar.append(t["garmin_workout_id"])
    treinos.sort(key=lambda t: t.get("data") or "")
    return treinos, [g for g in cancelar if g], sorted(mudam)


async def restaurar_versao_anterior(user_id: str, semana_inicio: str | None = None) -> dict:
    """Volta a semana para a foto mais recente que de fato muda alguma coisa.

    Sem `semana_inicio`, desfaz a última alteração do atleta em qualquer semana.
    Foto igual à semana atual (o portal salva sem ter mudado nada) é marcada como
    usada e pulada — senão o atleta pediria "desfazer" e nada aconteceria.

    O que a foto NÃO leva de volta, por dia:
    - dia com `resultado` fica como está: o plano dele virou histórico;
    - `execucao` (checklist da academia) do documento atual é mantida;
    - `garmin_workout_id` só volta se for o mesmo de agora — o da foto pode já
      ter sido apagado do relógio. Os ids atuais que deixam de valer saem em
      `garmin_ids_cancelar` para o caller apagar do Garmin, senão o pull do sync
      traz o treino descartado de volta.

    Lança LookupError se não houver o que desfazer.
    """
    db = get_db()
    filtro = {"user_id": user_id, "usada": False, "origem": {"$ne": ORIGEM_DESFAZER}}
    if not semana_inicio:
        # Sem semana informada, a pilha é a da semana da alteração mais recente.
        ultima = await db.semanas_versoes.find_one(filtro, sort=[("criado_em", -1)])
        if not ultima:
            raise LookupError("Não há alteração guardada para desfazer.")
        semana_inicio = ultima["semana_inicio"]
    filtro["semana_inicio"] = semana_inicio

    versao = None
    atual = await db.semanas.find_one(
        {"semana_inicio": semana_inicio, "user_id": user_id}) or {}
    async for v in db.semanas_versoes.find(filtro).sort("criado_em", -1):
        treinos, cancelar, mudam = _plano_restauracao(v["doc"], atual)
        if mudam:
            versao = v
            break
        await db.semanas_versoes.update_one({"_id": v["_id"]}, {"$set": {"usada": True}})
    if not versao:
        raise LookupError("Não há alteração guardada para desfazer nesta semana.")

    sem = versao["semana_inicio"]
    foto = versao["doc"]
    # Extras têm endpoints próprios e não entram no desfazer.
    extras = [t for t in atual.get("treinos", []) if t.get("origem") == "extra"]

    await guardar_versao(user_id, sem, ORIGEM_DESFAZER, db=db)
    novo_doc = {k: v for k, v in foto.items() if k != "_id"}
    novo_doc.update({
        "semana_inicio": sem,
        "user_id": user_id,
        "treinos": treinos + extras,
        "atualizado_em": agora_versao(),
    })
    await db.semanas.replace_one({"semana_inicio": sem, "user_id": user_id},
                                 novo_doc, upsert=True)
    await db.semanas_versoes.update_one({"_id": versao["_id"]}, {"$set": {"usada": True}})

    logger.info("restaurar_versao_anterior user=%s semana=%s foto=%s (%s) dias=%s",
                user_id, sem, versao["criado_em"], versao["origem"], mudam)
    return {
        "semana_inicio": sem,
        "versao_de": versao["criado_em"],
        "origem_desfeita": versao["origem"],
        "dias_restaurados": mudam,
        "treinos": treinos,
        "garmin_ids_cancelar": cancelar,
    }
