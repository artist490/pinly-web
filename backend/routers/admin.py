# Маршруты админки: /api/admin/* за require_admin (владелец сайта).
# Очередь жалоб и апелляций живёт в routers/moderation.py — здесь всё
# остальное: обзор, пользователи, пины, группы, комментарии, задачи,
# система и журнал действий.

import sqlite3

from fastapi import APIRouter, Depends, Query, Request

from .. import admin, ratelimit
from ..deps import require_admin
from ..schemas import (
    AdminCommentActionBody,
    AdminGroupActionBody,
    AdminJobActionBody,
    AdminPinActionBody,
    AdminUserActionBody,
)

router = APIRouter()


def _admin(request: Request, me: sqlite3.Row) -> sqlite3.Row:
    """Общий лимит записи в панели: 120 действий в час с одного адреса."""
    ratelimit.rate_limit(request, "admin-write", limit=120, window_s=3600.0)
    return me


@router.get("/api/admin/overview")
def admin_overview(_: sqlite3.Row = Depends(require_admin)) -> dict:
    return admin.overview()


@router.get("/api/admin/users")
def admin_users(
    q: str = "",
    status: str = "all",
    sort: str = "created",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return admin.list_users(q, status, sort, limit, offset)


@router.get("/api/admin/users/{user_id}")
def admin_user_detail(user_id: str, _: sqlite3.Row = Depends(require_admin)) -> dict:
    return admin.user_detail(user_id)


@router.post("/api/admin/users/{user_id}/action")
def admin_user_action(
    user_id: str,
    body: AdminUserActionBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    _admin(request, me)
    return admin.user_action(me, user_id, body.action)


@router.get("/api/admin/pins")
def admin_pins(
    q: str = "",
    status: str = "all",
    sort: str = "created",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return admin.list_pins(q, status, sort, limit, offset)


@router.post("/api/admin/pins/{pin_id}/action")
def admin_pin_action(
    pin_id: str,
    body: AdminPinActionBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    _admin(request, me)
    return admin.pin_action(me, pin_id, body.action)


@router.get("/api/admin/groups")
def admin_groups(
    q: str = "",
    status: str = "all",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return admin.list_groups(q, status, limit, offset)


@router.post("/api/admin/groups/{group_id}/action")
def admin_group_action(
    group_id: str,
    body: AdminGroupActionBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    _admin(request, me)
    return admin.group_action(me, group_id, body.action)


@router.get("/api/admin/comments")
def admin_comments(
    q: str = "",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return admin.list_comments(q, limit, offset)


@router.post("/api/admin/comments/{comment_id}/action")
def admin_comment_action(
    comment_id: str,
    body: AdminCommentActionBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    _admin(request, me)
    return admin.comment_action(me, comment_id, body.action)


@router.get("/api/admin/jobs")
def admin_jobs(
    status: str = "all",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return admin.list_jobs(status, limit, offset)


@router.post("/api/admin/jobs/{job_id}/action")
def admin_job_action(
    job_id: str,
    body: AdminJobActionBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    _admin(request, me)
    return admin.job_action(me, job_id, body.action)


@router.get("/api/admin/system")
def admin_system(_: sqlite3.Row = Depends(require_admin)) -> dict:
    return admin.system_info()


@router.get("/api/admin/audit")
def admin_audit(
    limit: int = Query(100, ge=1, le=200),
    _: sqlite3.Row = Depends(require_admin),
) -> dict:
    return {"audit": admin.audit_list(limit)}
