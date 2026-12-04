# Коды подтверждения почты: выдача, проверка, попытки и срок жизни.
#
# Открытый код не хранится: в email_codes лежит HMAC-SHA256 от user_id и
# кода на секрете подписи сессий. Утечка базы не даёт войти по чужому коду,
# а перебор ограничен счётчиком attempts в самой строке кода.

import hashlib
import hmac
import re
import secrets
import sqlite3
import time

from fastapi import HTTPException

from .accounts import EMAIL_RE, user_row
from .db import connection
from .session import signing_secret

CODE_TTL_S = 15 * 60
# повторная отправка не чаще раза в минуту: иначе форма «Отправить ещё раз»
# превращается в бесплатный генератор писем на чужой адрес
RESEND_INTERVAL_S = 60
MAX_ATTEMPTS = 5

_CODE_RE = re.compile(r"^\d{6}$")


def normalise_email(email: str) -> str:
    return email.strip().lower()


def _digest(user_id: str, code: str) -> str:
    return hmac.new(signing_secret(), f"{user_id}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def issue(user: sqlite3.Row) -> str | None:
    """Выдать новый код и погасить прежние. None — код уже отправляли
    меньше RESEND_INTERVAL_S назад; вызывающий не должен считать это ошибкой.
    """
    now = time.time()
    with connection() as conn:
        last = conn.execute(
            "select created_at from email_codes where user_id = ? order by created_at desc limit 1",
            (user["id"],),
        ).fetchone()
        if last is not None and now - float(last["created_at"]) < RESEND_INTERVAL_S:
            return None
        code = f"{secrets.randbelow(1_000_000):06d}"
        # старые коды перестают работать сразу после повторной отправки
        conn.execute(
            "update email_codes set consumed_at = ? where user_id = ? and consumed_at is null",
            (now, user["id"]),
        )
        conn.execute(
            "insert into email_codes (user_id, email, code_hash, attempts, created_at, expires_at)"
            " values (?, ?, ?, 0, ?, ?)",
            (user["id"], user["email"], _digest(user["id"], code), now, now + CODE_TTL_S),
        )
    return code


def consume(email: str, code: str) -> sqlite3.Row:
    """Проверить код и пометить почту подтверждённой. Ошибки — 400/429 с
    машинным кодом в detail; фронтенд показывает свой текст.

    Неудачная попытка увеличивает attempts и коммитится: иначе HTTPException
    откатил бы транзакцию и счётчик попыток не рос бы никогда.
    """
    address = normalise_email(email)
    if not EMAIL_RE.match(address) or not _CODE_RE.match(code):
        raise HTTPException(400, "invalid_code")

    outcome = "invalid_code"
    row: sqlite3.Row | None = None
    with connection() as conn:
        candidate = conn.execute("select * from users where email = ?", (address,)).fetchone()
        if candidate is None:
            # сравнение с фиктивным хешем: неизвестный адрес не должен
            # отвечать заметно быстрее существующего
            hmac.compare_digest(_digest("0" * 36, code), "0" * 64)
        elif candidate["email_verified"]:
            # уже подтверждён: код повторно не принимаем, сессию выдаст вход
            outcome = "invalid_code"
        else:
            record = conn.execute(
                "select * from email_codes where user_id = ? and consumed_at is null"
                " and expires_at >= ? order by created_at desc limit 1",
                (candidate["id"], time.time()),
            ).fetchone()
            if record is None:
                outcome = "code_expired"
            elif int(record["attempts"]) >= MAX_ATTEMPTS:
                outcome = "too_many_attempts"
            elif not hmac.compare_digest(record["code_hash"], _digest(candidate["id"], code)):
                conn.execute(
                    "update email_codes set attempts = attempts + 1 where id = ?",
                    (record["id"],),
                )
                outcome = "invalid_code"
            else:
                # rowcount закрывает гонку двух одновременных подтверждений:
                # второй запрос не «погасит» код ещё раз
                changed = conn.execute(
                    "update email_codes set consumed_at = ? where id = ? and consumed_at is null",
                    (time.time(), record["id"]),
                ).rowcount
                if changed == 1:
                    conn.execute(
                        "update users set email_verified = 1 where id = ?", (candidate["id"],)
                    )
                    row = user_row(conn, candidate["id"])
                    outcome = "ok"

    if outcome == "too_many_attempts":
        raise HTTPException(429, outcome)
    if outcome != "ok" or row is None:
        raise HTTPException(400, outcome)
    return row
