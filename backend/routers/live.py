# Маршрут живого канала: GET /api/live — SSE-поток на одного человека.
#
# Формат: text/event-stream, каждая строка «data: {json}\n\n», где json —
# {"kind": "notifications" | "chats" | "pins" | "comments", ...}. Содержимое
# события — только повод перечитать свои данные обычным GET: список
# уведомлений, счётчик, сообщения чата. Так права, пагинация и формат
# остаются в одном месте, а не дублируются в потоке.
#
# Первым уходит {"kind": "ready"} — клиент знает, что канал поднялся, и
# делает один догоняющий запрос (события, случившиеся до подписки, в поток
# не попадают).
#
# Cookie-сессия проверяется обычным current_user: анонимный EventSource
# получает 401 и не открывается, потоков на гостей не бывает.

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from .. import live
from ..deps import current_user

router = APIRouter()

SSE_HEADERS = {
    # Поток нельзя кэшировать и нельзя сжимать: буферизация убивает
    # мгновенность (сжатие ждёт накопления блока).
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    # nginx и подобные иначе копят ответ в буфере.
    "X-Accel-Buffering": "no",
}


@router.get("/api/live")
async def live_stream(request: Request, me=Depends(current_user)) -> StreamingResponse:
    return StreamingResponse(
        live.stream(request, me["id"]),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
