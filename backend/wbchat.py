# WB Chat-бот Pinly: привязка аккаунта и доставка уведомлений в чат.
#
# Один бот на два дела (backend/wbbot.py — команды и кнопки):
#   • личные уведомления — те же события, что в колокольчике и пуше;
#   • админка владельца — новые жалобы/апелляции и вердикты из чата.
#
# Привязка: человек получает одноразовый код в /settings и отправляет боту
# «/start КОД». Код живёт 10 минут и гасится первым использованием; чат и
# аккаунт связаны один-к-одному (новый чат заменяет старый).
#
# Доставка — задачей очереди (jobs): сеть и retry не в запросе. В отличие
# от push уведомления зовутся из синхронных обработчиков FastAPI (пул
# потоков без event loop), поэтому здесь два пути постановки: обычный
# asyncio-таск, если петля есть, и jobs.enqueue_sync — если её нет.
#
# Выключатель PINLY_WBCHAT_ENABLED=1 + PINLY_WBCHAT_BOT_TOKEN; без любого
# из них модуль молчит, сеть не зовётся, а /settings показывает «недоступно».

import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import sqlite3
import time

from . import jobs, wbchat_api
from .db import connection
from .notification_text import message_text
from .session import signing_secret

log = logging.getLogger("pinly.wbchat")

LINK_CODE_TTL_S = 600.0  # 10 минут — как у кода из письма
LINK_CODE_LEN = 8  # 4 байта hex: 8 знаков, удобно диктовать
MAX_CODE_LEN = 32
MAX_TEXT_LEN = 4000

# живые задачи постановки (как в push.py): без ссылки gc может убить задачу
_tasks: set[asyncio.Task] = set()


def _code_digest(user_id: str, code: str) -> str:
    """HMAC кода привязки. В базе лежит только он: утечка таблицы не даёт
    готовых кодов, а сравнение идёт hmac.compare_digest (без раннего выхода).
    Привязка к user_id не даёт перенести хэш на чужой аккаунт."""
    return hmac.new(
        signing_secret(),
        f"wbchat:{user_id}:{code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def enabled() -> bool:
    """Бот включён, только если есть и флаг, и токен: половина конфигурации
    не должна включать неработающий канал."""
    return (
        os.environ.get("PINLY_WBCHAT_ENABLED", "") == "1"
        and bool(os.environ.get("PINLY_WBCHAT_BOT_TOKEN", "").strip())
    )


def bot_name() -> str:
    """Имя бота для подсказки в /settings; пусто — UI скажет «боту Pinly»."""
    return (os.environ.get("PINLY_WBCHAT_BOT_NAME") or "").strip()


def public_url() -> str:
    """Адрес сайта для ссылки в сообщении: как в письмах (mail.public_url)."""
    raw = os.environ.get("PINLY_PUBLIC_URL") or os.environ.get("NEXT_PUBLIC_SITE_URL") or ""
    return raw.strip().rstrip("/") or "http://localhost:3000"


# --- привязка чата к аккаунту ---


def create_link_code(user_id: str) -> dict:
    """Выдать одноразовый код привязки. Новый код гасит прежние коды человека:
    на экране настроек виден только последний, старые не должны жить тайно.

    В базе остаётся только HMAC-хэш кода (см. _code_digest); сам код видит
    лишь человек в /settings и бот в сообщении /start.
    """
    now = time.time()
    expires_at = now + LINK_CODE_TTL_S
    for _ in range(5):
        code = secrets.token_hex(LINK_CODE_LEN // 2).upper()
        digest = _code_digest(user_id, code)
        try:
            with connection() as conn:
                conn.execute("delete from wbchat_link_codes where user_id = ?", (user_id,))
                conn.execute(
                    "insert into wbchat_link_codes (code, user_id, expires_at, created_at) "
                    "values (?, ?, ?, ?)",
                    (digest, user_id, expires_at, now),
                )
            return {
                "code": code,
                "expiresAt": int(expires_at * 1000),
                "botName": bot_name(),
            }
        except sqlite3.IntegrityError:
            # совпадение хэшей практически невозможно, но пробуем ещё
            continue
    raise RuntimeError("не удалось подобрать код привязки")


def link_from_code(chat_id: int, raw_code: str) -> tuple[str, sqlite3.Row | None]:
    """Погасить код и привязать чат. Возвращает ("ok"|"invalid", user).

    Код ищем по активным строкам и HMAC: в базе нет открытого кода, поэтому
    выбирать по нему напрямую нельзя. Активных строк мало (секунды-минуты
    жизни и одна на аккаунт), так что перебор здесь дешевле отдельного индекса.
    """
    code = (raw_code or "").strip().upper()
    if not code or len(code) > MAX_CODE_LEN:
        return "invalid", None
    now = time.time()
    with connection() as conn:
        rows = conn.execute(
            "select * from wbchat_link_codes where used_at is null and expires_at >= ?",
            (now,),
        ).fetchall()
        row = None
        for candidate in rows:
            if hmac.compare_digest(
                candidate["code"], _code_digest(candidate["user_id"], code)
            ):
                row = candidate
                break
        if row is None:
            return "invalid", None
        user = conn.execute("select * from users where id = ?", (row["user_id"],)).fetchone()
        if user is None or user["is_blocked"] or not user["email_verified"]:
            return "invalid", None
        conn.execute(
            "update wbchat_link_codes set used_at = ? where code = ?", (now, row["code"])
        )
        # чат ↔ аккаунт один-к-одному: новый чат заменяет прежний, а чужой
        # чат, случайно привязанный к тому же аккаунту, отвязывается
        conn.execute(
            "delete from wbchat_links where user_id = ? or chat_id = ?",
            (user["id"], int(chat_id)),
        )
        conn.execute(
            "insert into wbchat_links (user_id, chat_id, created_at) values (?, ?, ?)",
            (user["id"], int(chat_id), now),
        )
    return "ok", user


# --- подтверждение почты через WB Chat ---


def _verification_digest(user_id: str, code: str) -> str:
    return hmac.new(
        signing_secret(),
        f"wbchat-verify:{user_id}:{code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_verification_code(user_id: str) -> dict:
    """Код подтверждения почты для уже проверенной пары email+password.

    Отдельная таблица, а не wbchat_link_codes: привязка уведомлений требует
    подтверждённого адреса, а здесь адрес как раз и подтверждается.
    """
    now = time.time()
    expires_at = now + LINK_CODE_TTL_S
    for _ in range(5):
        code = secrets.token_hex(LINK_CODE_LEN // 2).upper()
        digest = _verification_digest(user_id, code)
        try:
            with connection() as conn:
                conn.execute("delete from wbchat_verifications where user_id = ?", (user_id,))
                conn.execute(
                    "insert into wbchat_verifications (code_hash, user_id, expires_at, created_at) "
                    "values (?, ?, ?, ?)",
                    (digest, user_id, expires_at, now),
                )
            return {
                "code": code,
                "expiresAt": int(expires_at * 1000),
                "botName": bot_name(),
                "botUrl": bot_url(),
            }
        except sqlite3.IntegrityError:
            continue
    raise RuntimeError("не удалось подобрать код подтверждения")


def bot_url() -> str:
    """Ссылка на бота, если она настроена; иначе пусто — UI даст инструкцию."""
    return (os.environ.get("PINLY_WBCHAT_BOT_URL") or "").strip()


def _find_verification(conn, raw_code: str, *, consumed: bool | None):
    code = (raw_code or "").strip().upper()
    if not code or len(code) > MAX_CODE_LEN:
        return None
    now = time.time()
    sql = (
        "select * from wbchat_verifications "
        "where claimed_at is null and expires_at >= ?"
    )
    if consumed is True:
        sql += " and consumed_at is not null"
    elif consumed is False:
        sql += " and consumed_at is null"
    rows = conn.execute(sql, (now,)).fetchall()
    for row in rows:
        if hmac.compare_digest(row["code_hash"], _verification_digest(row["user_id"], code)):
            return row
    return None


def verify_email_from_code(chat_id: int, raw_code: str) -> tuple[str, sqlite3.Row | None]:
    """Погасить код подтверждения и пометить адрес подтверждённым.

    Заодно привязывает чат: человек уже написал боту, и повторно просить
    код в настройках ради уведомлений было бы странно.
    """
    now = time.time()
    with connection() as conn:
        row = _find_verification(conn, raw_code, consumed=False)
        if row is None:
            return "invalid", None
        user = conn.execute("select * from users where id = ?", (row["user_id"],)).fetchone()
        if user is None or user["is_blocked"]:
            return "invalid", None
        conn.execute(
            "update wbchat_verifications set consumed_at = ? where code_hash = ?",
            (now, row["code_hash"]),
        )
        conn.execute(
            "update users set email_verified = 1 where id = ?", (user["id"],)
        )
        conn.execute(
            "delete from wbchat_links where user_id = ? or chat_id = ?",
            (user["id"], int(chat_id)),
        )
        conn.execute(
            "insert into wbchat_links (user_id, chat_id, created_at) values (?, ?, ?)",
            (user["id"], int(chat_id), now),
        )
        conn.execute("delete from email_codes where user_id = ? and consumed_at is null", (user["id"],))
        user = conn.execute("select * from users where id = ?", (user["id"],)).fetchone()
    return "ok", user


def claim_verification(raw_code: str) -> tuple[str, sqlite3.Row | None]:
    """Забрать сессию после подтверждения ботом.

    pending — код ещё не отправлен боту или бот не успел его погасить.
    ok — адрес подтверждён, код гасится окончательно и повторно не сработает.
    """
    now = time.time()
    with connection() as conn:
        row = _find_verification(conn, raw_code, consumed=None)
        if row is None:
            return "invalid", None
        user = conn.execute("select * from users where id = ?", (row["user_id"],)).fetchone()
        if user is None or user["is_blocked"] or not user["email_verified"]:
            return "pending", None
        conn.execute(
            "update wbchat_verifications set claimed_at = ? where code_hash = ?",
            (now, row["code_hash"]),
        )
        conn.execute("delete from wbchat_verifications where user_id = ? and code_hash <> ?",
                     (row["user_id"], row["code_hash"]))
    return "ok", user


def linked_chat(user_id: str) -> int | None:
    """Чат для уведомлений пользователя; забаненный/неподтверждённый — молчит."""
    with connection() as conn:
        row = conn.execute(
            "select l.chat_id from wbchat_links l join users u on u.id = l.user_id "
            "where l.user_id = ? and u.is_blocked = 0 and u.email_verified = 1",
            (user_id,),
        ).fetchone()
    return int(row["chat_id"]) if row is not None else None


def user_of_chat(chat_id: int) -> sqlite3.Row | None:
    """Владелец чата (строка users) или None для непривязанного чата."""
    with connection() as conn:
        return conn.execute(
            "select u.* from wbchat_links l join users u on u.id = l.user_id "
            "where l.chat_id = ?",
            (int(chat_id),),
        ).fetchone()


def status(user_id: str) -> dict:
    with connection() as conn:
        row = conn.execute(
            "select created_at from wbchat_links where user_id = ?", (user_id,)
        ).fetchone()
    return {
        "enabled": enabled(),
        "linked": row is not None,
        "linkedAt": int(row["created_at"] * 1000) if row is not None else None,
        "botName": bot_name(),
    }


def unlink_user(user_id: str) -> bool:
    """Отвязать чат от аккаунта. Повторный клик не ошибка."""
    with connection() as conn:
        cur = conn.execute("delete from wbchat_links where user_id = ?", (user_id,))
        conn.execute("delete from wbchat_link_codes where user_id = ?", (user_id,))
        return cur.rowcount > 0


def remove_user_rows(conn: sqlite3.Connection, user_id: str) -> None:
    """Чистка при удалении аккаунта (erasure.py): ссылки и коды уходят."""
    conn.execute("delete from wbchat_links where user_id = ?", (user_id,))
    conn.execute("delete from wbchat_link_codes where user_id = ?", (user_id,))
    conn.execute("delete from wbchat_verifications where user_id = ?", (user_id,))


# --- личные уведомления ---


def _notification_url(ntype: str, pin_id: str | None, actor_id: str) -> str:
    base = public_url()
    if pin_id:
        return f"{base}/pin/{pin_id}"
    if ntype == "follow" and actor_id:
        return f"{base}/profile/{actor_id}"
    if ntype == "message":
        return f"{base}/messages"
    return base


def format_notification(body: str, ntype: str, pin_id: str | None, actor_id: str) -> str:
    """Текст сообщения в чате: заголовок, событие и ссылка на нужный экран."""
    url = _notification_url(ntype, pin_id, actor_id)
    return f"Pinly\n{body}\n{url}"


@jobs.handler("wbchat_notify")
async def deliver_notification(payload: dict) -> None:
    """Отправить уведомление в привязанный чат. Ошибка сети — на retry jobs."""
    if not enabled():
        return
    user_id = payload.get("userId") or ""
    chat_id = linked_chat(user_id)
    if chat_id is None:
        return
    ntype = payload.get("ntype") or ""
    actor_id = payload.get("actorId") or ""
    pin_id = payload.get("pinId") or None
    with connection() as conn:
        body = message_text(conn, actor_id, ntype, pin_id)
    if not body:
        return
    text = format_notification(body, ntype, pin_id, actor_id)
    await wbchat_api.send_message(chat_id, text[:MAX_TEXT_LEN])


def _enqueue(kind: str, payload: dict) -> None:
    """Поставить задачу из любого контекста: с петлёй — таском, без неё —
    синхронной записью в очередь (sync-маршруты FastAPI живут в потоках)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        jobs.enqueue_sync(kind, payload)
        return

    async def _put() -> None:
        await jobs.enqueue(kind, payload)

    task = loop.create_task(_put())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def notify_user(user_id: str, actor_id: str, ntype: str, pin_id: str | None) -> None:
    """Поставить доставку уведомления в WB Chat. Выключенный бот или
    непривязанный чат не создают задачу вовсе."""
    if not enabled() or linked_chat(user_id) is None:
        return
    _enqueue(
        "wbchat_notify",
        {"userId": user_id, "actorId": actor_id, "ntype": ntype, "pinId": pin_id},
    )


# --- админские уведомления ---


def _owner_email() -> str:
    return os.environ.get("PINLY_OWNER_EMAIL", "").strip().lower()


def admin_chat_ids() -> list[int]:
    """Чаты владельца: только подтверждённый, незабаненный аккаунт с email
    из PINLY_OWNER_EMAIL. Локальный обход админки (PINLY_ALLOW_LOCAL_ADMIN)
    сюда не относится — бот работает только по явному владельцу."""
    email = _owner_email()
    if not email:
        return []
    with connection() as conn:
        rows = conn.execute(
            "select l.chat_id from wbchat_links l join users u on u.id = l.user_id "
            "where lower(u.email) = ? and u.email_verified = 1 and u.is_blocked = 0",
            (email,),
        ).fetchall()
    return [int(r["chat_id"]) for r in rows]


@jobs.handler("wbchat_admin")
async def deliver_admin(payload: dict) -> None:
    """Сообщение владельцу (новая жалоба/апелляция). Сбой одному чату не
    должен мешать остальным: ловим и идём дальше."""
    if not enabled():
        return
    text = str(payload.get("text") or "")[:MAX_TEXT_LEN]
    markup = payload.get("markup")
    if not text:
        return
    for chat_id in admin_chat_ids():
        try:
            await wbchat_api.send_message(chat_id, text, markup if isinstance(markup, dict) else None)
        except wbchat_api.WbChatError as exc:
            log.warning("wbchat админу не доставлено: %s", exc)


def notify_admins(text: str, markup: dict | None = None) -> None:
    """Пинг владельцу в WB Chat. Если владелец не привязал чат — тишина."""
    if not enabled() or not admin_chat_ids():
        return
    _enqueue("wbchat_admin", {"text": text[:MAX_TEXT_LEN], "markup": markup})
