# Деталь пина-загрузки: /api/pin/{id}. Лента и картинки живут в Node
# (src/lib/server/feed.ts, src/app/api/img); Node ходит сюда только за «up-» пинами.

from fastapi import APIRouter, HTTPException

from ..pins import get_user_pin

router = APIRouter()


@router.get("/api/pin/{pin_id}")
async def api_pin(pin_id: str) -> dict:
    pin = get_user_pin(pin_id)
    if pin is None:
        raise HTTPException(404, "pin not found")
    return pin
