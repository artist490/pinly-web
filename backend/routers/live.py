# Маршрут живого канала: GET /api/live — SSE-поток на одного человека.
#
# Формат: text/event-stream, каждая строка «data: {json}\n\n», где json —
# {"kind": "notifications" | "chats", ...}. Содержимое события — только
# повод перечитать свои данные обычным GET: список уведомлений, счётчик,
# сообщения чата. Так права, пагинация и формат остаются в одном месте,
# а не дублируются в потоке.
#
# Первым уходит {"kind": "ready"} — клиент знает, что канал поднялся, и
# делает один догоняющий запрос (события, случившиеся до подписки, в поток
# не попадают).
#
# Cookie-сессия проверяется обычным current_user: анонимный EventSource
# получает 401 и не открывается, потоков на гостей не бывает.

import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from .. import live
from ..deps import current_user

router = APIRouter()


def _event(payload: dict) -> str:
    """Одна SSE-запись. ensure_ascii=False — имена людей остаются читаемыми
    в отладке, кириллица в JSON не раздувается в \\uXXXX."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/api/live")
async def live_stream(request: Request, me=Depends(current_user)) -> StreamingResponse:
    user_id = me["id"]

    async def events():
        queue = live.subscribe(user_id)
        try:
            # Готовность канала: клиент догоняет пропущенное одним запросом.
            yield _event({"kind": "ready"})
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=live.HEARTBEAT_S)
                except asyncio.TimeoutError:
                    # Комментарий, а не data: браузер его не покажет, но
                    # соединение останется живым (см. HEARTBEAT_S).
                    yield ": ping\n\n"
                    continue
                yield _event(payload)
        finally:
            live.unsubscribe(user_id, queue)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            # Поток нельзя кэшировать и нельзя сжимать: буферизация убивает
            # мгновенность (сжатие ждёт накопления блока).
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            # nginx и подобные иначе копят ответ в буфере.
            "X-Accel-Buffering": "no",
        },
    )
