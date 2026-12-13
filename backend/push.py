# Push-уведомления через Expo Push API.
#
# Канал возврата в приложение: без пула человек узнаёт о сообщении, только
# открыв приложение. Токены устройств лежат в device_tokens (миграция
# 0004), отправка идёт задачей очереди (jobs) — сеть и retry не в запросе.
#
# Выключатель PINLY_PUSH_ENABLED: по умолчанию пушей нет, и это же —
# аварийный рычаг. В тестах флаг не ставится: HTTP к exp.host не звался.
#
# Переменные окружения:
#   PINLY_PUSH_ENABLED=1 — включить отправку.

import asyncio
import logging
import os
import threading
import time
from collections import deque

import httpx

from . import jobs
from .db import connection
from .sslctx import shared_ssl_context

log = logging.getLogger("pinly.push")

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
TIMEOUT_S = 10.0
# Экспо принимает пачками до 100 сообщений
CHUNK = 100

# живые задачи постановки (см. notify_user)
_tasks: set[asyncio.Task] = set()

# Синхронные маршруты (лайки, реакции, комментарии, подписки) выполняются в
# threadpool: asyncio.get_running_loop() там всегда бросает RuntimeError, и пуш
# молча терялся — работал только из async-маршрутов. Такие вызовы складываем в
# потокобезопасную очередь, а pending_loop() перекладывает её в jobs из цикла.
_pending: deque[tuple[str, str, str, str | None]] = deque(maxlen=500)
_pending_lock = threading.Lock()


def push_enabled() -> bool:
    return os.environ.get("PINLY_PUSH_ENABLED", "") == "1"


# --- токены устройств ---


def save_token(user_id: str, token: str, platform: str) -> None:
    """Запомнить устройство. Повторная регистрация того же токена обновляет
    last_seen и владельца (токен переживает перелогин на другом аккаунте —
    устройство одно, владелец последний)."""
    now = time.time()
    with connection() as conn:
        conn.execute(
            "insert into device_tokens (token, user_id, platform, created_at, last_seen) "
            "values (?, ?, ?, ?, ?) on conflict(token) do update set "
            "user_id = excluded.user_id, platform = excluded.platform, last_seen = excluded.last_seen",
            (token, user_id, platform, now, now),
        )


def remove_token(user_id: str, token: str) -> bool:
    """Забыть устройство. Свой токен: чужой не удаляем даже по совпадению строк."""
    with connection() as conn:
        cur = conn.execute(
            "delete from device_tokens where token = ? and user_id = ?", (token, user_id)
        )
        return cur.rowcount > 0


def tokens_of(user_id: str) -> list[str]:
    with connection() as conn:
        rows = conn.execute(
            "select token from device_tokens where user_id = ?", (user_id,)
        ).fetchall()
    return [r["token"] for r in rows]


# --- тексты уведомлений ---
#
# По-русски, с именем автора: «Аня» → «Аня сохранила ваш пин». Род слова не
# знаем — формы без рода: «Новый лайк», «Новый комментарий».


async def _message(conn, user_id: str, actor_id: str, ntype: str, pin_id: str | None) -> dict | None:
    actor = conn.execute(
        "select display_name from users where id = ?", (actor_id,)
    ).fetchone()
    name = (actor["display_name"] if actor else "") or "Кто-то"
    pin_title = ""
    if pin_id:
        row = conn.execute("select title from pins where id = ?", (pin_id,)).fetchone()
        if row:
            pin_title = row["title"] or ""
    quotes = f" «{pin_title[:40]}»" if pin_title else ""

    texts = {
        "like": f"{name} нравится ваш пин{quotes}",
        "save": f"{name} сохранил ваш пин{quotes}",
        "comment": f"{name} прокомментировал ваш пин{quotes}",
        "reply": f"{name} ответил на ваш комментарий",
        "follow": f"{name} подписался на вас",
        "comment_like": f"{name} нравится ваш комментарий",
        "group_pin": f"{name} добавил пин в вашу группу",
        "group_poster": f"{name} разрешил вам публиковать в группу",
        "message": f"Новое сообщение от {name}",
    }
    body = texts.get(ntype)
    if not body:
        return None
    return {
        "title": "Pinly",
        "body": body,
        "data": {"type": ntype, "pinId": pin_id or "", "userId": actor_id},
        # звук и вибрация: тихий пуш человек не видит, канал перестаёт работать
        "sound": "default",
    }


@jobs.handler("push")
async def _push(payload: dict) -> None:
    if not push_enabled():
        return
    user_id = payload.get("userId") or ""
    tokens = tokens_of(user_id)
    if not tokens:
        return
    messages: list[dict] = []
    with connection() as conn:
        for token in tokens:
            msg = await _message(
                conn, user_id, payload.get("actorId") or "", payload.get("ntype") or "",
                payload.get("pinId") or None,
            )
            if msg:
                messages.append({"to": token, **msg})
    if not messages:
        return
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), timeout=TIMEOUT_S) as client:
            # пачками: один длинный запрос на 100 токенов вместо сотни мелких
            for i in range(0, len(messages), CHUNK):
                res = await client.post(EXPO_PUSH_URL, json=messages[i : i + CHUNK])
                res.raise_for_status()
    except Exception:
        # пуш не критичен: уведомление и так лежит в приложении
        log.exception("push send failed for %s", user_id[:8])


def notify_user(user_id: str, actor_id: str, ntype: str, pin_id: str | None) -> None:
    """Поставить пуш вслед за уведомлением. Вне соединения: задача коммитится
    отдельно, потеря задачи — потеря пула, не уведомления.

    Из async-маршрута кладём задачу в живой цикл; из синхронного (threadpool
    anyio) цикла нет — складываем в очередь, её заберёт pending_loop. Раньше
    второй случай молча выходил, и пуши не уходили для лайков, реакций,
    комментариев, ответов и подписок.
    """
    if not push_enabled():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        with _pending_lock:
            _pending.append((user_id, actor_id, ntype, pin_id))
        return
    # ссылки на задачи держим в множестве — иначе сборщик мусора может убить
    # задачу до выполнения
    task = loop.create_task(_enqueue_job(user_id, actor_id, ntype, pin_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _enqueue_job(user_id: str, actor_id: str, ntype: str, pin_id: str | None) -> None:
    await jobs.enqueue(
        "push", {"userId": user_id, "actorId": actor_id, "ntype": ntype, "pinId": pin_id}
    )


async def drain_pending() -> int:
    """Переложить пуши из синхронной очереди в jobs. Возвращает, сколько ушло."""
    moved = 0
    while True:
        with _pending_lock:
            if not _pending:
                return moved
            user_id, actor_id, ntype, pin_id = _pending.popleft()
        try:
            await _enqueue_job(user_id, actor_id, ntype, pin_id)
            moved += 1
        except Exception:
            # очередь вспомогательная: одна неудача не должна останавливать
            # разбор остальных и ронять фоновую задачу
            log.exception("не удалось поставить пуш для %s", user_id[:8])


async def pending_loop(interval_s: float = 5.0) -> None:
    """Фоновая задача приложения: разбирает очередь из sync-маршрутов."""
    while True:
        try:
            await drain_pending()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("разбор очереди пушей упал")
        await asyncio.sleep(interval_s)
