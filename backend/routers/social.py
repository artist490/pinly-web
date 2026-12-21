# Маршруты соцблока: /api/users* (профили, подписки), комментарии,
# /api/feed/subscriptions.

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from .. import boards, challenges, live, notifications, ratelimit, recommendations, social
from ..deps import current_user, optional_user
from ..schemas import CommentBody

router = APIRouter()


def _publish_comments(pin_id: str | None) -> None:
    """Разбудить открытые страницы пина: они перечитают комментарии обычным GET."""
    if pin_id:
        live.publish(live.pin_topic(pin_id), "comments", pinId=pin_id)


@router.get("/api/users/suggest")
def users_suggest(
    request: Request, q: str = "", me: sqlite3.Row = Depends(current_user)
) -> dict:
    """Подсказки @упоминаний для поля комментария: только вошедшим, только
    имя и аватар. Объявлен до /api/users/{user_id}, иначе FastAPI принял бы
    «suggest» за id пользователя."""
    ratelimit.rate_limit(request, "user_suggest", limit=120, window_s=60.0)
    return {"users": social.suggest_mention_users(me["id"], q)}


@router.get("/api/users/{user_id}")
def user_profile(user_id: str, viewer: sqlite3.Row | None = Depends(optional_user)) -> dict:
    return {"user": social.profile(user_id, viewer["id"] if viewer else None)}


@router.get("/api/users/{user_id}/pins")
def user_pins(user_id: str, limit: int | None = Query(None, ge=1, le=200)) -> dict:
    """Пины автора. Без ?limit= — все, как было до появления параметра;
    потолок 200 — чтобы страница мастера не отдавала сотни карточек в HTML.
    """
    return {"pins": social.user_pins(user_id, limit)}


@router.get("/api/users/{user_id}/boards")
def user_boards(user_id: str) -> dict:
    """Публичные (не секретные) доски пользователя."""
    return {"boards": social.user_boards(user_id)}


@router.post("/api/users/{user_id}/follow")
def follow(user_id: str, request: Request, me: sqlite3.Row = Depends(current_user)) -> dict:
    ratelimit.rate_limit(request, "follow", limit=60, window_s=3600.0)
    social.follow(me["id"], user_id)
    notifications.notify_follow(me["id"], user_id)
    return {"ok": True}


@router.delete("/api/users/{user_id}/follow")
def unfollow(user_id: str, me: sqlite3.Row = Depends(current_user)) -> dict:
    social.unfollow(me["id"], user_id)
    return {"ok": True}


@router.put("/api/users/{user_id}/block")
def block_user(user_id: str, me: sqlite3.Row = Depends(current_user)) -> dict:
    social.block_user(me["id"], user_id)
    return {"ok": True}


@router.delete("/api/users/{user_id}/block")
def unblock_user(user_id: str, me: sqlite3.Row = Depends(current_user)) -> dict:
    social.unblock_user(me["id"], user_id)
    return {"ok": True}


@router.get("/api/feed/subscriptions")
def subscriptions_feed(me: sqlite3.Row = Depends(current_user)) -> dict:
    """Загрузки пользователей, на которых подписан + их публичные доски."""
    return social.subscriptions_feed(me["id"])


@router.get("/api/pin/{pin_id}/comments")
def comments_list(
    pin_id: str, viewer: sqlite3.Row | None = Depends(optional_user)
) -> dict:
    return {"comments": social.list_comments(pin_id, viewer["id"] if viewer else None)}


@router.get("/api/pin/{pin_id}/comments/live")
async def comments_live(
    pin_id: str, request: Request, viewer: sqlite3.Row | None = Depends(optional_user)
) -> StreamingResponse:
    """SSE-поток комментариев пина: публичный пин открыт гостям, скрытый
    или неопубликованный — только владельцу (иначе поток утекал бы фактом
    существования и временем изменений)."""
    if not social.pin_visible(pin_id, viewer["id"] if viewer else None):
        raise HTTPException(404, "pin not found")
    return StreamingResponse(
        live.stream(request, live.pin_topic(pin_id)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/pin/{pin_id}/savers")
def pin_savers(
    pin_id: str,
    limit: int = Query(12, ge=1, le=50),
    viewer: sqlite3.Row | None = Depends(optional_user),
) -> dict:
    return boards.savers(pin_id, limit)


@router.get("/api/me/recommendations")
def me_recommendations(me: sqlite3.Row = Depends(current_user)) -> dict:
    return recommendations.recommendations(me["id"])


@router.get("/api/challenges/current")
def challenge_current() -> dict:
    return challenges.current()


@router.post("/api/pin/{pin_id}/comments")
def comments_create(
    pin_id: str, body: CommentBody, request: Request, me: sqlite3.Row = Depends(current_user)
) -> dict:
    ratelimit.rate_limit(request, "comment", limit=30, window_s=3600.0)
    comment_id = social.add_comment(me["id"], pin_id, body.text, body.parent_id)
    if body.parent_id:
        # ответ уведомляет автора родительского комментария
        parent_author = social.parent_author_id(body.parent_id)
        if parent_author:
            notifications.notify_reply(me["id"], parent_author, pin_id)
        exclude = [me["id"]]
        if parent_author:
            exclude.append(parent_author)
        for recipient in social.mention_recipients(me["id"], body.text, exclude):
            notifications.notify_mention(me["id"], recipient, pin_id)
    else:
        notifications.notify_comment(me["id"], pin_id)
        for recipient in social.mention_recipients(me["id"], body.text, [me["id"]]):
            notifications.notify_mention(me["id"], recipient, pin_id)
    _publish_comments(pin_id)
    return {"ok": True, "id": comment_id}


@router.delete("/api/comments/{comment_id}")
def comments_delete(comment_id: str, me: sqlite3.Row = Depends(current_user)) -> Response:
    pin_id = social.pin_id_of_comment(comment_id)
    social.delete_comment(me["id"], comment_id)
    _publish_comments(pin_id)
    return Response(status_code=204)


@router.put("/api/comments/{comment_id}/like")
def comment_like(comment_id: str, request: Request, me: sqlite3.Row = Depends(current_user)) -> dict:
    ratelimit.rate_limit(request, "comment_like", limit=300, window_s=60.0)
    pin_id = social.pin_id_of_comment(comment_id)
    likes = social.like_comment(me["id"], comment_id)
    notifications.notify_comment_like(me["id"], comment_id)
    _publish_comments(pin_id)
    return {"ok": True, "likes": likes}


@router.delete("/api/comments/{comment_id}/like")
def comment_unlike(comment_id: str, me: sqlite3.Row = Depends(current_user)) -> dict:
    pin_id = social.pin_id_of_comment(comment_id)
    likes = social.unlike_comment(me["id"], comment_id)
    _publish_comments(pin_id)
    return {"ok": True, "likes": likes}
