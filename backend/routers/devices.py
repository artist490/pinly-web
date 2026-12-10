# Регистрация устройств для push-уведомлений: /api/devices*.
#
# Токен выдаёт Expo (expo-notifications на клиенте), сервер хранит пару
# «токен → пользователь». Сессия обязательна: чужой токен не сохранить и
# не удалить.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import push
from ..deps import current_user

router = APIRouter()

MAX_TOKEN_LEN = 128
PLATFORMS = ("android", "ios", "web")


class DeviceBody(BaseModel):
    token: str
    platform: str = "android"


def _clean(token: str) -> str:
    token = (token or "").strip()
    if not token or len(token) > MAX_TOKEN_LEN:
        raise HTTPException(422, "invalid token")
    return token


def _clean_platform(platform: str) -> str:
    platform = (platform or "").strip().lower()
    if platform not in PLATFORMS:
        raise HTTPException(422, "invalid platform")
    return platform


@router.post("/api/devices")
def devices_register(body: DeviceBody, me: sqlite3.Row = Depends(current_user)) -> dict:
    push.save_token(me["id"], _clean(body.token), _clean_platform(body.platform))
    return {"ok": True}


@router.post("/api/devices/remove")
def devices_remove(body: DeviceBody, me: sqlite3.Row = Depends(current_user)) -> dict:
    removed = push.remove_token(me["id"], _clean(body.token))
    if not removed:
        # идемпотентно: устройство уже забыто — повторный клик не ошибка
        pass
    return {"ok": True}
