# Маршруты досок: /api/boards* — свои доски, содержимое, секретность и
# публичный срез для чужих.

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import boards, notifications, pins, ratelimit
from ..deps import current_user, optional_user
from ..schemas import (
    AIBoardBody,
    BoardCollaboratorBody,
    BoardPostBody,
    BoardTitleBody,
    MAX_PIN_DATA_BYTES,
    pin_card_json,
)

router = APIRouter()


@router.get("/api/boards")
def boards_list(user: sqlite3.Row = Depends(current_user)) -> dict:
    return {"boards": boards.list_mine(user["id"])}


@router.post("/api/boards")
def boards_create(
    body: BoardTitleBody, request: Request, user: sqlite3.Row = Depends(current_user)
) -> dict:
    ratelimit.rate_limit(request, "board", limit=50, window_s=3600.0)
    return {
        "board": boards.create(user["id"], body.title, body.is_secret, body.if_missing)
    }


@router.post("/api/boards/ai")
async def boards_ai(
    body: AIBoardBody, request: Request, user: sqlite3.Row = Depends(current_user)
) -> dict:
    """Собрать доску по теме: semantic-поиск по описанию словами, доска
    создаётся пустой, пины отдаются на предпросмотр — сохранит клиент
    существующим PUT /api/boards/{id}/pins/{pin_id}.

    Статичный путь объявлен раньше параметрических (см. server.py)."""
    ratelimit.rate_limit(request, "board", limit=20, window_s=3600.0)
    prompt = (body.prompt or "").strip()
    board = boards.create(user["id"], body.title, body.is_secret, if_missing=True)
    found = await pins.semantic_search(prompt, limit=min(max(body.limit, 1), 40)) if prompt else []
    return {"board": board, "pins": found}


@router.patch("/api/boards/{board_id}")
def boards_rename(
    board_id: str, body: BoardTitleBody, user: sqlite3.Row = Depends(current_user)
) -> dict:
    return {"board": boards.rename(user["id"], board_id, body.title)}


@router.delete("/api/boards/{board_id}")
def boards_delete(board_id: str, user: sqlite3.Row = Depends(current_user)) -> Response:
    boards.delete(user["id"], board_id)
    return Response(status_code=204)


@router.put("/api/boards/{board_id}/pins/{pin_id}")
async def board_pins_put(
    board_id: str, pin_id: str, request: Request, user: sqlite3.Row = Depends(current_user)
) -> Response:
    """Положить карточку пина в доску: телом запроса приходит сам пин."""
    raw = await request.body()
    if len(raw) > MAX_PIN_DATA_BYTES:
        raise HTTPException(413, "pin_data too large")
    try:
        card = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "invalid json")
    boards.save_pin(user["id"], board_id, pin_id, pin_card_json(card, pin_id))
    # уведомление владельцу пина: его работу сохранили в доску
    notifications.notify_save(user["id"], pin_id)
    return Response(status_code=204)


@router.delete("/api/boards/{board_id}/pins/{pin_id}")
def board_pins_delete(
    board_id: str, pin_id: str, user: sqlite3.Row = Depends(current_user)
) -> Response:
    boards.unsave_pin(user["id"], board_id, pin_id)
    return Response(status_code=204)


@router.put("/api/boards/{board_id}/secret")
def board_secret(board_id: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    return {"isSecret": boards.toggle_secret(user["id"], board_id)}


@router.get("/api/boards/{board_id}/public")
def board_public(board_id: str) -> dict:
    return {"board": boards.public_board(board_id)}


@router.post("/api/boards/{board_id}/post")
def board_post_publish(
    board_id: str,
    body: BoardPostBody,
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    board = boards.publish_post(user["id"], board_id, body.text)
    for follower_id in boards.post_followers(user["id"]):
        notifications.notify_board_post(user["id"], follower_id, board_id)
    return {"board": board}


@router.delete("/api/boards/{board_id}/post")
def board_post_unpublish(
    board_id: str, user: sqlite3.Row = Depends(current_user)
) -> Response:
    boards.unpublish_post(user["id"], board_id)
    return Response(status_code=204)


@router.post("/api/boards/{board_id}/collaborators")
def board_collaborators_add(
    board_id: str,
    body: BoardCollaboratorBody,
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    collaborators = boards.add_collaborator(user["id"], board_id, body.user_id)
    notifications.notify_board_invite(user["id"], body.user_id, board_id)
    return {"collaborators": collaborators}


@router.delete("/api/boards/{board_id}/collaborators/{user_id}")
def board_collaborators_remove(
    board_id: str,
    user_id: str,
    user: sqlite3.Row = Depends(current_user),
) -> Response:
    boards.remove_collaborator(user["id"], board_id, user_id)
    return Response(status_code=204)


@router.get("/api/boards/{board_id}/similar")
def board_similar(
    board_id: str,
    limit: int = 12,
    user: sqlite3.Row | None = Depends(optional_user),
) -> dict:
    """Пины, похожие на всю доску (усреднённый вектор её пинов)."""
    viewer = user["id"] if user else None
    return {"pins": pins.similar_to_board(board_id, viewer, limit)}
