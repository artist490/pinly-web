# Маршруты модерации: POST /api/reports — жалобы вошедших,
# /api/admin/reports* — очередь и вердикты за RequireAdmin.

import sqlite3

from fastapi import APIRouter, Depends, Query, Request

from .. import digest, moderation, ratelimit
from ..deps import current_user, require_admin
from ..schemas import AppealBody, AppealResolveBody, ReportBody, ResolveBody

router = APIRouter()


@router.post("/api/reports")
def report_create(body: ReportBody, request: Request, me: sqlite3.Row = Depends(current_user)) -> dict:
    ratelimit.rate_limit(request, "report", limit=20, window_s=3600.0)
    report_id = moderation.create_report(me["id"], body.target_type, body.target_id, body.reason)
    return {"ok": True, "id": report_id}


@router.post("/api/appeals")
def appeal_create(body: AppealBody, request: Request, me: sqlite3.Row = Depends(current_user)) -> dict:
    """Апелляция автора: «мой пин скрыли ошибочно». Одна на пин."""
    ratelimit.rate_limit(request, "appeal", limit=5, window_s=3600.0)
    return moderation.file_appeal(me["id"], body.pin_id, body.text)


@router.get("/api/admin/appeals")
def admin_appeals(
    limit: int = Query(100, ge=1, le=200), _: sqlite3.Row = Depends(require_admin)
) -> dict:
    return {"appeals": moderation.open_appeals(limit)}


@router.post("/api/admin/appeals/{appeal_id}/resolve")
def admin_appeal_resolve(
    appeal_id: str,
    body: AppealResolveBody,
    request: Request,
    me: sqlite3.Row = Depends(require_admin),
) -> dict:
    ratelimit.rate_limit(request, "resolve", limit=120, window_s=3600.0)
    return moderation.resolve_appeal(me["id"], appeal_id, body.action)


def _digest_secret_ok(request: Request) -> bool:
    """Планировщик (CI, cron) не имеет cookie: свой секрет в env."""
    import os

    token = os.environ.get("PINLY_DIGEST_TOKEN", "").strip()
    if not token:
        return False
    header = request.headers.get("authorization") or ""
    # compare_digest: == вернул бы результат по первому несовпадающему
    # байту, и токен теоретически можно проверить по времени ответа.
    # Сравниваем байты: на str с не-ASCII символами compare_digest бросает
    # TypeError (заголовки приходят в latin-1), и запрос получал 500, а не 401.
    import hmac

    return hmac.compare_digest(header.encode("utf-8"), f"Bearer {token}".encode("utf-8"))


@router.post("/api/admin/digest")
def admin_digest(request: Request) -> dict:
    """Отправить дайджест сейчас. Доступ: владелец по сессии или планировщик
    по Bearer-секрету PINLY_DIGEST_TOKEN (CI-расписание)."""
    if not _digest_secret_ok(request):
        require_admin(request)  # бросит 401/403
    return digest.send_digest(days=7)


@router.get("/api/admin/reports")
def admin_reports(
    limit: int = Query(100, ge=1, le=200), _: sqlite3.Row = Depends(require_admin)
) -> dict:
    return {"reports": moderation.open_reports(limit)}


@router.post("/api/admin/reports/{report_id}/resolve")
def admin_resolve(
    report_id: str, body: ResolveBody, request: Request, me: sqlite3.Row = Depends(require_admin)
) -> dict:
    ratelimit.rate_limit(request, "resolve", limit=120, window_s=3600.0)
    return moderation.resolve_report(me["id"], report_id, body.action)
