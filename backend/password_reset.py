# Сброс забытого пароля по одноразовой ссылке.
#
# В базе лежит только HMAC-SHA256 от токена на секрете подписи сессий: утечка
# базы не даёт сменить чужой пароль. Ссылка живёт полчаса и сгорает целиком
# после успешной смены; повторная отправка гасит прежние ссылки.
#
# Смена пароля поднимает session_version в той же транзакции, поэтому все
# прежние сессии (в том числе украденные) перестают работать.

import hashlib
import hmac
import secrets
import sqlite3
import time

from fastapi import HTTPException

from .accounts import hash_password, user_row
from .db import connection
from .session import signing_secret

# Полчаса: человек успевает найти письмо, но ссылка из старого ящика не живёт
# неделями.
TTL_S = 30 * 60
# Не чаще раза в минуту на аккаунт: иначе форма «забыли пароль» становится
# генератором писем на чужой адрес.
RESEND_INTERVAL_S = 60


def _digest(token: str) -> str:
    return hmac.new(signing_secret(), token.encode("utf-8"), hashlib.sha256).hexdigest()


def issue(user: sqlite3.Row) -> str | None:
    """Выдать токен сброса. None — письмо уже отправляли меньше минуты назад."""
    now = time.time()
    with connection() as conn:
        last = conn.execute(
            "select created_at from password_resets where user_id = ? order by created_at desc limit 1",
            (user["id"],),
        ).fetchone()
        if last is not None and now - float(last["created_at"]) < RESEND_INTERVAL_S:
            return None
        token = secrets.token_urlsafe(32)
        # новая ссылка отменяет прежние: два одновременно живых токена не нужны
        conn.execute(
            "update password_resets set used_at = ? where user_id = ? and used_at is null",
            (now, user["id"]),
        )
        conn.execute(
            "insert into password_resets (user_id, token_hash, created_at, expires_at) values (?, ?, ?, ?)",
            (user["id"], _digest(token), now, now + TTL_S),
        )
        # старые строки не копим: после истечения они бесполезны
        conn.execute("delete from password_resets where expires_at < ?", (now - TTL_S,))
    return token


def consume(token: str, new_password: str) -> sqlite3.Row:
    """Сменить пароль по токену. Ошибки — 400 weak_password/invalid_token/token_expired."""
    if len(new_password) < 8:
        raise HTTPException(400, "weak_password")
    value = (token or "").strip()
    if len(value) < 16:
        raise HTTPException(400, "invalid_token")

    now = time.time()
    outcome = "invalid_token"
    row: sqlite3.Row | None = None
    with connection() as conn:
        record = conn.execute(
            "select * from password_resets where token_hash = ? and used_at is null",
            (_digest(value),),
        ).fetchone()
        if record is None:
            # сравнение с фиктивным хешем: несуществующий токен не должен
            # отвечать заметно быстрее существующего
            hmac.compare_digest(_digest(value), "0" * 64)
        elif float(record["expires_at"]) < now:
            outcome = "token_expired"
        else:
            changed = conn.execute(
                "update users set password_hash = ?, session_version = session_version + 1 where id = ?",
                (hash_password(new_password), record["user_id"]),
            ).rowcount
            if changed == 1:
                # все ссылки этого аккаунта сгорают вместе с паролем
                conn.execute(
                    "update password_resets set used_at = ? where user_id = ? and used_at is null",
                    (now, record["user_id"]),
                )
                row = user_row(conn, record["user_id"])
                outcome = "ok"
    if outcome != "ok" or row is None:
        raise HTTPException(400, outcome)
    return row
