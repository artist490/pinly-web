# Мгновенные события для одного человека: шина между обработчиками и
# SSE-потоком /api/live (см. routers/live.py).
#
# Зачем: до этого сайт узнавал о чужом действии опросом раз в 15 секунд.
# «Лайкнули ваш пин» появлялось с задержкой до тика, а в фоновой вкладке —
# только при возврате. Здесь событие доходит за миллисекунды и без опроса.
#
# Устройство: в памяти процесса лежит реестр «user_id -> открытые потоки».
# Обработчик, который что-то изменил, зовёт publish(); каждый открытый
# поток получает одну строку и перечитывает свои данные обычным GET.
# Событие — это будильник, а не данные: не нужно описывать формат ленты,
# права и пагинацию второй раз, и клиент не доверяет содержимому события.
#
# Ограничение, зафиксированное честно: реестр живёт в памяти одного
# процесса. Сейчас бэкенд запускается одним uvicorn-воркером (см. Dockerfile
# и README), поэтому этого достаточно. С несколькими воркерами или с двумя
# машинами понадобится общая шина (Redis pub/sub или SQLite LISTEN);
# тогда меняется только этот файл, интерфейс publish/subscribe остаётся.
#
# ПОТОКИ: обработчики FastAPI здесь синхронные (def, а не async def) и
# работают в пуле потоков. Поэтому publish() вызывается из чужого потока —
# в очередь кладём через loop.call_soon_threadsafe, а реестр защищён Lock.

import asyncio
import json
import logging
import threading

log = logging.getLogger("pinly.live")

# Как часто поток напоминает о себе, если событий нет. Сеть и браузер рвут
# молчащий поток сами (таймауты прокси обычно 30–60 с), а комментарий-пинг
# стоит 5 байт и держит соединение живым.
HEARTBEAT_S = 20.0

# Очередь на одну вкладку. События — «перечитай», поэтому при переполнении
# выбрасываем новое: одно пробуждение всё равно покроет все изменения.
QUEUE_MAX = 16

_lock = threading.Lock()
# user_id -> список пар (петля, очередь). Пара, а не просто очередь: publish()
# приходит из другого потока и должен будить именно ту петлю, в которой
# живёт подписка.
_subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

# --- виды событий (kind в payload) ---
# Список закрытый: клиент подписан на каналы, а не разбирает произвольные
# строки. Новый вид события добавляется здесь и в src/lib/live.ts.
KINDS = ("notifications", "chats", "pins", "comments")


def pin_topic(pin_id: str) -> str:
    """Ключ подписки на комментарии одного пина: тот же реестр, что у людей.
    Публичные комментарии видят все, поэтому поток привязан к пину, а не к
    пользователю; права проверяет маршрут до подписки."""
    return f"pin:{pin_id}"


def event_line(payload: dict) -> str:
    """Одна SSE-запись. ensure_ascii=False — кириллица не раздувается."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream(request, key: str):
    """SSE-поток для ключа реестра: ready, события и ping-пульс."""
    queue = subscribe(key)
    try:
        yield event_line({"kind": "ready"})
        while True:
            if await request.is_disconnected():
                break
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except asyncio.TimeoutError:
                # Комментарий, а не data: браузер его не покажет, но
                # соединение останется живым (см. HEARTBEAT_S).
                yield ": ping\n\n"
                continue
            yield event_line(payload)
    finally:
        unsubscribe(key, queue)


def subscribe(user_id: str) -> asyncio.Queue:
    """Открыть поток для человека. Вызывать только из корутины: нужна её петля."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
    with _lock:
        _subscribers.setdefault(user_id, []).append((loop, queue))
    log.info("live: подписка %s (всего %d)", user_id[:8], count())
    return queue


def unsubscribe(user_id: str, queue: asyncio.Queue) -> None:
    """Закрыть поток. Чистим пустой список, чтобы реестр не рос от визитов."""
    with _lock:
        subs = _subscribers.get(user_id)
        if not subs:
            return
        _subscribers[user_id] = [item for item in subs if item[1] is not queue]
        if not _subscribers[user_id]:
            _subscribers.pop(user_id, None)
    log.info("live: отписка %s (всего %d)", user_id[:8], count())


def publish(user_id: str, kind: str, **data: object) -> None:
    """Разбудить открытые вкладки человека. Безопасно из любого потока.

    Вызывается после записи в БД: если транзакция откатится, клиент просто
    сделает один лишний GET и ничего не увидит — это дешевле, чем держать
    отложенную очередь «опубликовать после коммита».
    """
    if not user_id or kind not in KINDS:
        return
    payload = {"kind": kind, **data}
    with _lock:
        subs = list(_subscribers.get(user_id, ()))
    for loop, queue in subs:
        try:
            loop.call_soon_threadsafe(_offer, queue, payload)
        except RuntimeError:
            # Петля закрыта: вкладку закрыли между снимком реестра и отправкой.
            continue


def _offer(queue: asyncio.Queue, payload: dict) -> None:
    try:
        queue.put_nowait(payload)
    except asyncio.QueueFull:
        # Медленная вкладка: событий не копим, «перечитай» достаточно одного.
        pass


def count() -> int:
    """Сколько потоков открыто всего. Для логов и тестов."""
    with _lock:
        return sum(len(items) for items in _subscribers.values())


def reset() -> None:
    """Сбросить реестр. Только для тестов: процессы pytest живут параллельно
    и не должны видеть подписки друг друга."""
    with _lock:
        _subscribers.clear()
