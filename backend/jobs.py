# Очередь фоновых задач на SQLite.
#
# Зачем: эмбеддинг, авто-модерация и письма — внешние API, и пока они
# выполняются внутри запроса, загрузка пина ждёт чужих сервисов, а сбой
# провайдера задерживает ответ. Теперь роутер только ставит задачу, делает
# это воркер.
#
# Как устроено:
#   • enqueue() пишет строку в jobs и возвращается сразу;
#   • worker_loop() крутится фоновым asyncio-заданием приложения, раз в секунду
#     забирает очередную задачу (атомарно: update … where status='queued'),
#     выполняет и удаляет; при неудаче — retry с нарастающей паузой;
#   • «зависшие» running-задачи (процесс умер на середине) возвращаются в
#     очередь на старте;
#   • PINLY_JOBS_INLINE=1 — режим тестов: обработчик вызывается прямо в
#     enqueue, как до появления очереди.
#
# Один воркер на процесс. Несколько процессов (uvicorn --workers) тоже
# работают: заявка на задачу атомарная, каждая строка выполнится один раз.

import asyncio
import json
import logging
import os
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable

from .db import connection

log = logging.getLogger("pinly.jobs")

POLL_S = 1.0
# паузы перед повторами: 5 секунд, потом 30, потом сдаться
BACKOFF_S = (5.0, 30.0, 120.0)

Handler = Callable[[dict], Awaitable[None]]
_handlers: dict[str, Handler] = {}


def handler(kind: str) -> Callable[[Handler], Handler]:
    """Регистрация обработчика: async def fn(payload: dict) -> None."""

    def wrap(fn: Handler) -> Handler:
        _handlers[kind] = fn
        return fn

    return wrap


def enabled() -> bool:
    """Очередь выключается флагом: тогда роутеры работают по-старому, вызывая
    обработчики прямо в запросе (аварийный рычаг на проде)."""
    return os.environ.get("PINLY_JOBS_DISABLED", "") != "1"


def inline() -> bool:
    """Режим тестов: задача выполняется в enqueue, без воркера."""
    return os.environ.get("PINLY_JOBS_INLINE", "") == "1"


# --- обработчики ---
#
# Обработчики грузят пин из базы по id из payload: так задача остаётся
# компактной и не держит в JSON целую карточку. Пин, удалённый до обработки,
# просто не находится — задача считается выполненной.


async def _load_card(pin_id: str) -> dict | None:
    from . import pins

    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None:
            return None
        return pins.build_cards(conn, [row])[0]


@handler("vectorize")
async def _vectorize(payload: dict) -> None:
    from . import pins

    pin = await _load_card(payload["pinId"])
    if pin is not None:
        await pins.vectorize(pin)


@handler("autoreview")
async def _autoreview(payload: dict) -> None:
    from . import autoreview

    pin = await _load_card(payload["pinId"])
    if pin is not None:
        await autoreview.review_pin(pin)


@handler("alt")
async def _alt(payload: dict) -> None:
    """Alt-описание картинки от ИИ (доступность и SEO). Пишется один раз:
    пусто в базе — значит описания нет, и модель отвечает. Без ключа или при
    сбое провайдера задача просто выполняется без результата."""
    from . import autoreview, nemotron, pins

    pin_id = payload["pinId"]
    if not nemotron.nemotron_enabled():
        return
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None or (row["alt"] if "alt" in row.keys() else ""):
            return
        image = autoreview._local_image_bytes(conn, pin_id)
        if image is None and row["source_url"]:
            image = await autoreview._remote_image_bytes(row["source_url"])
    if image is None:
        return
    mime, data = image
    caption = await nemotron.nemotron_caption(data, mime, row["category"])
    if not caption:
        return
    with connection() as conn:
        conn.execute(
            "update pins set alt = ? where id = ? and alt = ''",
            (caption.strip()[:300], pin_id),
        )


# --- постановка и выполнение ---


async def enqueue(kind: str, payload: dict | None = None, delay_s: float = 0.0) -> str | None:
    """Поставить задачу. Возвращает id строки или None, если очередь выключена.

    Встроенный режим (тесты) выполняет обработчик немедленно — семантика та
    же, что у прямого вызова до появления очереди. Сбой обработчика в этом
    режиме роняет запрос, как и раньше: тест видит ошибку.
    """
    if not enabled():
        return None
    job = {"kind": kind, "payload": json.dumps(payload or {}), "attempts": 0}
    if inline():
        await _run_job(job)
        return None
    job_id = uuid.uuid4().hex
    now = time.time()
    try:
        with connection() as conn:
            conn.execute(
                "insert into jobs (id, kind, payload, status, run_at, created_at, updated_at) "
                "values (?, ?, ?, 'queued', ?, ?, ?)",
                (job_id, kind, job["payload"], now + delay_s, now, now),
            )
    except sqlite3.Error:
        # Очередь вспомогательная: упавшая постановка не должна превращать уже
        # созданный пин в 500 (повтор отправки дал бы дубль). Задачу теряем —
        # это видно в логе, модерация и векторизация не критичны для ответа.
        log.exception("не удалось поставить задачу %s", kind)
        return None
    return job_id


async def _run_job(job: dict) -> None:
    kind = job["kind"]
    fn = _handlers.get(kind)
    if fn is None:
        raise LookupError(f"нет обработчика для задачи {kind!r}")
    payload = json.loads(job["payload"] or "{}")
    await fn(payload)


async def run_pending(limit: int = 20) -> int:
    """Выполнить все готовые задачи. Возвращает число обработанных.

    Используется воркером и тестами (прогнать очередь вручную).
    """
    processed = 0
    while processed < limit:
        job = _claim()
        if job is None:
            break
        await _execute(job)
        processed += 1
    return processed


def _claim() -> dict | None:
    """Атомарно забрать одну готовую задачу: status queued, срок наступил."""
    now = time.time()
    with connection() as conn:
        row = conn.execute(
            "select * from jobs where status = 'queued' and run_at <= ? "
            "order by run_at limit 1",
            (now,),
        ).fetchone()
        if row is None:
            return None
        claimed = conn.execute(
            "update jobs set status = 'running', updated_at = ? "
            "where id = ? and status = 'queued'",
            (now, row["id"]),
        )
        if claimed.rowcount != 1:  # забрал другой воркер
            return None
        return dict(row)


async def _execute(job: dict) -> None:
    started = time.monotonic()
    try:
        await _run_job(job)
    except Exception as exc:
        attempts = job["attempts"] + 1
        failed = attempts >= job["max_attempts"]
        delay = BACKOFF_S[min(attempts, len(BACKOFF_S)) - 1]
        with connection() as conn:
            conn.execute(
                "update jobs set status = ?, attempts = ?, last_error = ?, "
                "run_at = ?, updated_at = ? where id = ?",
                (
                    "failed" if failed else "queued",
                    attempts,
                    str(exc)[:500],
                    time.time() + (0 if failed else delay),
                    time.time(),
                    job["id"],
                ),
            )
        log.warning(
            "задача %s #%s не удалась (попытка %s): %s",
            job["kind"], job["id"][:8], attempts, exc,
        )
        return
    with connection() as conn:
        conn.execute("delete from jobs where id = ?", (job["id"],))
    log.info(
        "задача %s #%s выполнена за %.0fмс",
        job["kind"], job["id"][:8], (time.monotonic() - started) * 1000,
    )


def requeue_stale() -> int:
    """Вернуть в очередь задачи, застрявшие в running: процесс умер на середине."""
    with connection() as conn:
        cur = conn.execute(
            "update jobs set status = 'queued', updated_at = ? where status = 'running'",
            (time.time(),),
        )
        return cur.rowcount


async def worker_loop() -> None:
    try:
        requeue_stale()
    except Exception:
        # База занята или ещё не готова: застрявшие running-задачи вернутся при
        # следующем старте, а воркер обязан выжить. Раньше исключение уносило
        # задачу целиком, и модерация, векторизация и пуши стояли молча до
        # перезапуска — без единой строки в логе.
        log.exception("requeue_stale упал — продолжаю без него")
    while True:
        try:
            processed = await run_pending()
        except Exception:
            log.exception("цикл воркера упал")
            processed = 0
        # спим всегда: даже после обработанных задач — пауза сглаживает пики
        await asyncio.sleep(POLL_S if processed == 0 else 0.05)
