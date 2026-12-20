# Тесты живого канала (backend/live.py и GET /api/live).
#
# Проверяем ровно то, что легко сломать незаметно: событие доходит до нужного
# человека, публикация из чужого потока (а обработчики FastAPI здесь
# синхронные, то есть живут в пуле потоков) не теряется, медленная вкладка не
# копит очередь, и анонимный поток не открывается вовсе.

import asyncio
import threading

import pytest

from backend import live


@pytest.fixture(autouse=True)
def _clean_registry():
    """Реестр — память процесса, а pytest гоняет тесты в одном процессе:
    подписки одного теста не должны попадать в другой."""
    live.reset()
    yield
    live.reset()


def test_publish_reaches_its_owner_only():
    async def scenario():
        mine = live.subscribe("user-a")
        other = live.subscribe("user-b")
        live.publish("user-a", "notifications")
        # корутине нужно отдать управление: call_soon_threadsafe кладёт в очередь
        # на следующей итерации петли
        await asyncio.sleep(0)
        got = mine.get_nowait()
        assert got["kind"] == "notifications"
        assert other.empty(), "чужое событие не должно будить постороннего"
        live.unsubscribe("user-a", mine)
        live.unsubscribe("user-b", other)

    asyncio.run(scenario())


def test_publish_from_another_thread():
    """Реальная картина: publish зовёт синхронный обработчик из пула потоков."""

    async def scenario():
        queue = live.subscribe("user-a")
        worker = threading.Thread(target=live.publish, args=("user-a", "chats"), kwargs={"chatId": "c1"})
        worker.start()
        worker.join()
        payload = await asyncio.wait_for(queue.get(), timeout=2.0)
        assert payload == {"kind": "chats", "chatId": "c1"}
        live.unsubscribe("user-a", queue)

    asyncio.run(scenario())


def test_unknown_kind_and_empty_user_are_ignored():
    async def scenario():
        queue = live.subscribe("user-a")
        live.publish("", "notifications")
        live.publish("user-a", "totally-unknown")
        await asyncio.sleep(0)
        assert queue.empty()
        live.unsubscribe("user-a", queue)

    asyncio.run(scenario())


def test_slow_tab_does_not_accumulate_events():
    """Очередь ограничена: события — это «перечитай», копить их бессмысленно."""

    async def scenario():
        queue = live.subscribe("user-a")
        for _ in range(live.QUEUE_MAX * 3):
            live.publish("user-a", "notifications")
        await asyncio.sleep(0)
        assert queue.qsize() == live.QUEUE_MAX
        live.unsubscribe("user-a", queue)

    asyncio.run(scenario())


def test_unsubscribe_cleans_registry():
    async def scenario():
        queue = live.subscribe("user-a")
        assert live.count() == 1
        live.unsubscribe("user-a", queue)
        assert live.count() == 0
        # повторная отписка не падает и ничего не портит
        live.unsubscribe("user-a", queue)
        assert live.count() == 0

    asyncio.run(scenario())


def test_stream_requires_session(client):
    """Гость поток не открывает: иначе это бесплатный счётчик SSE-соединений."""
    response = client.get("/api/live")
    assert response.status_code == 401


def test_stream_opens_for_user(user, client):
    """Поток поднялся и первым событием прислал готовность канала."""
    cookies = dict(user["cookies"])
    with client.stream("GET", "/api/live", cookies=cookies) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        # поток бесконечный, поэтому читаем только первую запись
        for line in response.iter_lines():
            if line.startswith("data: "):
                assert '"kind": "ready"' in line
                break
    assert live.count() == 0, "поток обязан снимать подписку при закрытии"


def test_comment_kind_and_pin_topic():
    """Комментарии пина живут в теме pin:<id>: событие будит только
    открытые страницы этого пина и несёт тот же kind, что ждёт клиент."""
    async def scenario():
        topic = live.pin_topic("pin-1")
        queue = live.subscribe(topic)
        live.publish(topic, "comments", pinId="pin-1")
        await asyncio.sleep(0)
        assert queue.get_nowait() == {"kind": "comments", "pinId": "pin-1"}
        live.unsubscribe(topic, queue)

    asyncio.run(scenario())


def test_notification_wakes_the_recipient(user):
    """Сквозной смысл канала: действие человека будит вкладку получателя.

    Проверяем на шине, а не через HTTP: подписка и публикация — тот же путь,
    что в бою (notifications._notify -> live.publish), только без ожидания
    второго браузера.
    """
    recipient = user["id"]

    async def scenario():
        queue = live.subscribe(recipient)
        live.publish(recipient, "notifications")
        payload = await asyncio.wait_for(queue.get(), timeout=2.0)
        assert payload["kind"] == "notifications"
        live.unsubscribe(recipient, queue)

    asyncio.run(scenario())
