# Маршруты лайков, реакций и «вкуса»: /api/likes*, /api/pin/{id}/reactions*,
# /api/taste/pins.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import boards, likes, notifications, ratelimit, reactions
from ..deps import current_user, optional_user
from ..schemas import MAX_PIN_ID_LEN

router = APIRouter()

# 300 в минуту — не квота, а упор для скрипта: каждый лайк пишет уведомление
# владельцу пина, и без потолка «лайк» превращается в канал доставки до кого
# угодно. Реальному человеку такая скорость не нужна. Константа — чтобы тест
# мог проверить сам факт упора на маленьком лимите, а не гонять 300 запросов.
LIKE_RATE_LIMIT = 300
LIKE_RATE_WINDOW_S = 60.0


@router.get("/api/likes")
def likes_list(user: sqlite3.Row = Depends(current_user)) -> dict:
    return {"likes": likes.list_pin_ids(user["id"])}


@router.put("/api/likes/{pin_id}")
def likes_put(
    pin_id: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    if len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "bad pin_id")
    # см. LIKE_RATE_LIMIT выше
    ratelimit.rate_limit(request, "like", limit=LIKE_RATE_LIMIT, window_s=LIKE_RATE_WINDOW_S)
    likes.add(user["id"], pin_id)
    # уведомление владельцу пина
    notifications.notify_like(user["id"], pin_id)
    return Response(status_code=204)


@router.delete("/api/likes/{pin_id}")
def likes_delete(
    pin_id: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    ratelimit.rate_limit(request, "like", limit=LIKE_RATE_LIMIT, window_s=LIKE_RATE_WINDOW_S)
    likes.remove(user["id"], pin_id)
    return Response(status_code=204)


@router.get("/api/pin/{pin_id}/reactions")
def reactions_get(
    pin_id: str, user: sqlite3.Row | None = Depends(optional_user)
) -> dict:
    """Счётчики реакций и свои реакции. Без сессии — только счётчики."""
    if len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "bad pin_id")
    viewer = user["id"] if user else None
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


# Сколько последних лайков/сохранений уходит в вектор вкуса. Тысячи id
# не нужны: вектор — сумма, и старые лайки весят столько же, сколько новые,
# а ответ идёт на каждый запрос ленты.
TASTE_SAMPLE = 500


@router.get("/api/taste/pins")
def taste_pins(user: sqlite3.Row | None = Depends(optional_user)) -> dict:
    """Лайки и сохранения пользователя: по этим id Node-лента строит
    вектор вкуса (умная лента). Без сессии — пустой список, не 401.
    Отозванный/забаненный/неподтверждённый токен пользователем не считается."""
    if user is None:
        return {"userId": None, "likeIds": [], "saveIds": []}
    user_id = user["id"]
    return {
        "userId": user_id,
        "likeIds": likes.list_pin_ids(user_id, TASTE_SAMPLE),
        "saveIds": boards.saved_pin_ids(user_id, TASTE_SAMPLE),
    }
