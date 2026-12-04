# Маршруты лайков, реакций и «вкуса»: /api/likes*, /api/pin/{id}/reactions*,
# /api/taste/pins.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import boards, likes, notifications, ratelimit, reactions
from ..deps import current_user, session_payload
from ..schemas import MAX_PIN_ID_LEN

router = APIRouter()


@router.get("/api/likes")
def likes_list(user: sqlite3.Row = Depends(current_user)) -> dict:
    return {"likes": likes.list_pin_ids(user["id"])}


@router.put("/api/likes/{pin_id}")
def likes_put(
    pin_id: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    if len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "bad pin_id")
    # 300 в минуту — не квота, а упор для скрипта: каждый лайк пишет
    # уведомление владельцу пина, и без потолка «лайк» превращается в канал
    # доставки до кого угодно. Реальному человеку такая скорость не нужна.
    ratelimit.rate_limit(request, "like", limit=300, window_s=60.0)
    likes.add(user["id"], pin_id)
    # уведомление владельцу пина
    notifications.notify_like(user["id"], pin_id)
    return Response(status_code=204)


@router.delete("/api/likes/{pin_id}")
def likes_delete(
    pin_id: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    ratelimit.rate_limit(request, "like", limit=300, window_s=60.0)
    likes.remove(user["id"], pin_id)
    return Response(status_code=204)


@router.get("/api/pin/{pin_id}/reactions")
def reactions_get(pin_id: str, request: Request) -> dict:
    """Счётчики реакций и свои реакции. Без сессии — только счётчики."""
    if len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "bad pin_id")
    payload = session_payload(request)
    viewer = payload.get("sub") if payload else None
    return reactions.summary(pin_id, viewer)


@router.put("/api/pin/{pin_id}/reactions/{kind}")
def reactions_put(
    pin_id: str, kind: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    if len(pin_id) > MAX_PIN_ID_LEN or kind not in reactions.KINDS:
        raise HTTPException(400, "bad reaction")
    ratelimit.rate_limit(request, "reaction", limit=300, window_s=60.0)
    if reactions.add(user["id"], pin_id, kind):
        notifications.notify_reaction(user["id"], pin_id, kind)
    return Response(status_code=204)


@router.delete("/api/pin/{pin_id}/reactions/{kind}")
def reactions_delete(
    pin_id: str, kind: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    if len(pin_id) > MAX_PIN_ID_LEN or kind not in reactions.KINDS:
        raise HTTPException(400, "bad reaction")
    ratelimit.rate_limit(request, "reaction", limit=300, window_s=60.0)
    reactions.remove(user["id"], pin_id, kind)
    return Response(status_code=204)


@router.get("/api/taste/pins")
def taste_pins(request: Request) -> dict:
    """Лайки и сохранения пользователя: по этим id Node-лента строит
    вектор вкуса (умная лента). Без сессии — пустой список, не 401."""
    payload = session_payload(request)
    if not payload or "sub" not in payload:
        return {"userId": None, "likeIds": [], "saveIds": []}
    user_id = payload["sub"]
    return {
        "userId": user_id,
        "likeIds": likes.list_pin_ids(user_id),
        "saveIds": boards.saved_pin_ids(user_id),
    }
