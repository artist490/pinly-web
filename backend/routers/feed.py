# Деталь пина-загрузки: /api/pin/{id}. Лента и картинки живут в Node
# (src/lib/server/feed.ts, src/app/api/img); Node ходит сюда только за «up-» пинами.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from ..deps import optional_user
from ..pins import get_user_pin, similar_pins

router = APIRouter()


@router.get("/api/pin/{pin_id}")
async def api_pin(
    pin_id: str, user: sqlite3.Row | None = Depends(optional_user)
) -> dict:
    # владелец видит свой неопубликованный пин (превью/трекер); гость и
    # чужой — только опубликованные, как раньше
    pin = get_user_pin(pin_id, user["id"] if user else None)
    if pin is None:
        raise HTTPException(404, "pin not found")
    return pin


@router.get("/api/pin/{pin_id}/similar")
def api_similar(pin_id: str, limit: int = 12) -> dict:
    """Похожие пины: векторное сходство, без вектора — категория и теги.
    Публичный: блок показывается и гостям, а пустой ответ — не ошибка."""
    return {"pins": similar_pins(pin_id, min(max(limit, 1), 40))}
