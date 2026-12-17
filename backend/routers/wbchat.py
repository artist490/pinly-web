# Маршруты привязки WB Chat: /api/wbchat/*.
#
# Сессия обязательна: код привязки — секрет, который превращает чужой чат
# в канал доставки уведомлений. Статус и отвязка доступны и при выключенном
# боте: человек должен видеть, что связь осталась, и уметь её убрать.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import ratelimit, wbchat
from ..deps import current_user

router = APIRouter()


@router.get("/api/wbchat/status")
def wbchat_status(me: sqlite3.Row = Depends(current_user)) -> dict:
    """Включён ли бот и привязан ли чат текущего аккаунта."""
    return wbchat.status(me["id"])


@router.post("/api/wbchat/link-code")
def wbchat_link_code(request: Request, me: sqlite3.Row = Depends(current_user)) -> dict:
    """Одноразовый код для /start в боте. Старые коды гасятся новым."""
    if not wbchat.enabled():
        raise HTTPException(404, "wbchat disabled")
    ratelimit.rate_limit(request, "wbchat-link", limit=10, window_s=3600.0)
    return wbchat.create_link_code(me["id"])


@router.delete("/api/wbchat/link")
def wbchat_unlink(me: sqlite3.Row = Depends(current_user)) -> Response:
    """Отвязать чат: уведомления в мессенджер больше не уходят."""
    wbchat.unlink_user(me["id"])
    return Response(status_code=204)
