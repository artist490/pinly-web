# -*- coding: utf-8 -*-
"""История поиска и профиль вкуса: /api/search/history, /api/taste/profile.

Запись истории доступна только вошедшему; аноним получает 204 без записи,
чтобы не хранить персональные данные гостей. Вектор фото приходит с клиента
(уже посчитанный), вектор текста бэкенд считает сам; ошибки модели не ломают
запись — текстовый запрос сохраняется без вектора.
"""

import logging
import math

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from .. import boards, embeddings, feed_feedback, likes, ratelimit, search_history
from ..deps import current_user, optional_user
from ..db import connection
from ..schemas import MAX_PIN_ID_LEN

log = logging.getLogger("pinly.search_history")

router = APIRouter()

SEARCH_HISTORY_RATE_LIMIT = 60
SEARCH_HISTORY_RATE_WINDOW_S = 60.0
MAX_QUERY_LEN = 200
KINDS = ("text", "image")
TASTE_SAMPLE = 500


class HistoryPayload(BaseModel):
    kind: str
    query: str = ""
    vector: list[float] | None = None
    category: str = ""


def _finite(vector: list[float]) -> bool:
    return bool(vector) and all(
        isinstance(v, (int, float)) and math.isfinite(float(v)) for v in vector
    )


@router.post("/api/search/history")
async def search_history_add(
    payload: HistoryPayload,
    request: Request,
    user=Depends(optional_user),
) -> Response:
    if user is None:
        return Response(status_code=204)
    ratelimit.rate_limit(
        request,
        "search-history",
        limit=SEARCH_HISTORY_RATE_LIMIT,
        window_s=SEARCH_HISTORY_RATE_WINDOW_S,
    )
    kind = (payload.kind or "").strip().lower()
    if kind not in KINDS:
        raise HTTPException(400, "bad kind")

    query = payload.query or ""
    if len(query) > MAX_QUERY_LEN:
        query = query[:MAX_QUERY_LEN]
    category = (payload.category or "").strip()[:80]
    enabled = embeddings.embeddings_enabled()
    model = embeddings.embed_model() if enabled else ""
    dim = int(embeddings.embed_dimensions() or 0) if enabled else 0

    vector: list[float] | None = None
    if kind == "text":
        normalized = search_history.normalize_query(query)[:MAX_QUERY_LEN]
        if not normalized:
            raise HTTPException(400, "empty query")
        query = normalized
        if enabled:
            try:
                vectors = await embeddings.embed_texts([normalized])
                if vectors:
                    candidate = [float(v) for v in vectors[0]]
                    if _finite(candidate):
                        vector = candidate
                    else:
                        vector = None
            except Exception:  # noqa: BLE001 — сбой модели не ломает запись
                log.warning("история поиска: эмбеддинг текста не удался", exc_info=True)
                vector = None
        if vector is not None and dim and len(vector) != dim:
            vector = None
        if vector is None:
            model, dim = "", 0
    else:
        incoming = payload.vector
        if not incoming or not _finite(incoming):
            raise HTTPException(400, "bad vector")
        vector = [float(v) for v in incoming]
        if enabled and len(vector) != dim:
            raise HTTPException(400, "bad vector dimensions")
        if not enabled:
            model, dim = "", 0

    with connection() as conn:
        search_history.record(
            conn,
            user["id"],
            kind,
            query=query if kind == "text" else "",
            vector=vector,
            category=category,
            model=model,
            dim=dim,
        )
    return Response(status_code=204)


@router.get("/api/search/history")
def search_history_list(
    limit: int = Query(50, ge=1, le=100),
    user=Depends(current_user),
) -> dict:
    with connection() as conn:
        items = search_history.list_history(conn, user["id"], limit)
    return {"items": items}


@router.delete("/api/search/history")
def search_history_clear(user=Depends(current_user)) -> Response:
    with connection() as conn:
        search_history.remove_all(conn, user["id"])
    return Response(status_code=204)


@router.delete("/api/search/history/{entry_id}")
def search_history_delete_one(entry_id: int, user=Depends(current_user)) -> Response:
    with connection() as conn:
        search_history.remove_one(conn, user["id"], entry_id)
    return Response(status_code=204)


class FeedbackPayload(BaseModel):
    pinId: str
    kind: str = "less"


@router.post("/api/feed/feedback")
def feed_feedback_add(
    payload: FeedbackPayload, request: Request, user=Depends(current_user)
) -> Response:
    """«Меньше такого»: пин не попадёт в персональную выдачу этого человека."""
    ratelimit.rate_limit(request, "feed-feedback", limit=120, window_s=60.0)
    kind = (payload.kind or "less").strip().lower()
    if kind not in feed_feedback.KINDS:
        raise HTTPException(400, "bad kind")
    pin_id = (payload.pinId or "").strip()
    if not pin_id or len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "bad pinId")
    with connection() as conn:
        feed_feedback.add(conn, user["id"], pin_id, kind)
    return Response(status_code=204)


@router.get("/api/taste/profile")
def taste_profile(user=Depends(optional_user)) -> dict:
    if user is None:
        return {
            "userId": None,
            "likeIds": [],
            "saveIds": [],
            "hideIds": [],
            "search": {
                "vector": None,
                "count": 0,
                "lastUsedAt": None,
                "model": None,
                "dim": 0,
                "version": "0",
            },
        }
    uid = user["id"]
    with connection() as conn:
        search = search_history.build_profile(conn, uid)
        hide_ids = feed_feedback.less_ids(conn, uid)
    return {
        "userId": uid,
        "likeIds": likes.list_pin_ids(uid, TASTE_SAMPLE),
        "saveIds": boards.saved_pin_ids(uid, TASTE_SAMPLE),
        "hideIds": hide_ids,
        "search": search,
    }
