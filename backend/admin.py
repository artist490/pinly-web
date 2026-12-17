# Админка: обзор, пользователи, пины, группы, комментарии, задачи, система
# и журнал действий. Доступ — только require_admin (deps.py): владелец сайта
# по PINLY_OWNER_EMAIL или явный локальный обход на стенде.
#
# Всё необратимое (удаление аккаунта и пина) идёт через erasure.py — тот же
# каскад, что у самоудаления пользователя, — а каждое действие пишется в
# admin_audit до или вместе с ним: след нужен именно для необратимых шагов.
#
# Списки пользователей и пинов фильтруются в Python, а не в SQL: lower() в
# SQLite понимает только ASCII, и кириллический поиск иначе не работает
# (та же причина, что в pins.search_user_pins). Объёмы у админки небольшие,
# полный скан здесь дешевле, чем отдельная нормализация.

import logging
import os
import sqlite3
import time
from pathlib import Path

from fastapi import HTTPException

from . import accounts, erasure, groups, jobs, local_text_moderation, mail, pins
from .db import DATA_DIR, DB_PATH, WEB_ROOT, connection
from .embeddings import embeddings_status, store as vector_store
from .nemotron import nemotron_enabled

log = logging.getLogger("pinly.admin")

USERS_PAGE = 50
PINS_PAGE = 50
GROUPS_PAGE = 50
COMMENTS_PAGE = 50
JOBS_PAGE = 50
AUDIT_PAGE = 100

# Сортировки списка пользователей: ключ из запроса обязан быть из белого
# списка, иначе он ушёл бы в ORDER BY как есть.
USER_SORTS = {
    "created": "u.created_at desc",
    "pins": "pins_count desc, u.created_at desc",
    "boards": "boards_count desc, u.created_at desc",
    "followers": "followers_count desc, u.created_at desc",
    "comments": "comments_count desc, u.created_at desc",
}

PIN_SORTS = {
    "created": "p.created_at desc",
    "likes": "likes_count desc, p.created_at desc",
    "saves": "saves_count desc, p.created_at desc",
    "comments": "comments_count desc, p.created_at desc",
}


def _ms(ts: float | None) -> int | None:
    return int(ts * 1000) if ts else None


def _count(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    return conn.execute(sql, args).fetchone()["c"]


# --- журнал действий ---


def record(actor: sqlite3.Row, action: str, target_type: str, target_id: str, detail: str = "") -> None:
    """Строка аудита. Пишется в своём соединении: действие могло уже
    закоммититься в erasure, и откат аудита из-за чужой ошибки не нужен."""
    try:
        with connection() as conn:
            conn.execute(
                "insert into admin_audit (actor_id, actor_email, action, target_type, target_id, detail, created_at) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (actor["id"], actor["email"], action, target_type, target_id, detail[:500], time.time()),
            )
    except Exception:
        log.exception("admin audit write failed: %s %s %s", action, target_type, target_id)


def audit_list(limit: int = AUDIT_PAGE) -> list[dict]:
    with connection() as conn:
        rows = conn.execute(
            "select * from admin_audit order by created_at desc limit ?", (limit,)
        ).fetchall()
        return [
            {
                "id": r["id"],
                "actorEmail": r["actor_email"],
                "action": r["action"],
                "targetType": r["target_type"],
                "targetId": r["target_id"],
                "detail": r["detail"],
                "createdAt": _ms(r["created_at"]),
            }
            for r in rows
        ]


# --- обзор ---


def overview() -> dict:
    """Счётчики для главной страницы панели и лента событий за 14 дней."""
    now = time.time()
    day_s = 86400.0
    with connection() as conn:
        users_total = _count(conn, "select count(*) as c from users")
        users_new_7d = _count(
            conn, "select count(*) as c from users where created_at >= ?", (now - 7 * day_s,)
        )
        users_blocked = _count(conn, "select count(*) as c from users where is_blocked = 1")
        users_unverified = _count(
            conn, "select count(*) as c from users where email_verified = 0"
        )
        pins_total = _count(conn, "select count(*) as c from pins")
        pins_new_7d = _count(
            conn, "select count(*) as c from pins where created_at >= ?", (now - 7 * day_s,)
        )
        pins_hidden = _count(conn, "select count(*) as c from pins where is_hidden = 1")
        pins_processing = _count(
            conn, "select count(*) as c from pins where status in ('processing', 'needs_review')"
        )
        boards_total = _count(conn, "select count(*) as c from boards")
        groups_total = _count(conn, "select count(*) as c from communities")
        groups_hidden = _count(
            conn, "select count(*) as c from communities where is_hidden = 1"
        )
        comments_total = _count(conn, "select count(*) as c from comments")
        comments_new_7d = _count(
            conn, "select count(*) as c from comments where created_at >= ?", (now - 7 * day_s,)
        )
        reports_open = _count(conn, "select count(*) as c from reports where status = 'open'")
        appeals_open = _count(conn, "select count(*) as c from appeals where status = 'open'")
        likes_total = _count(conn, "select count(*) as c from likes")
        chats_total = _count(conn, "select count(*) as c from chats")
        messages_total = _count(conn, "select count(*) as c from messages")
        jobs_queued = _count(conn, "select count(*) as c from jobs where status = 'queued'")
        jobs_failed = _count(conn, "select count(*) as c from jobs where status = 'failed'")
        jobs_running = _count(conn, "select count(*) as c from jobs where status = 'running'")
        events_7d = _count(
            conn, "select count(*) as c from events where ts >= ?", (now - 7 * day_s,)
        )
        visitors_7d = conn.execute(
            "select count(distinct visitor) as c from events where ts >= ?", (now - 7 * day_s,)
        ).fetchone()["c"]
        daily_rows = conn.execute(
            "select day, name, count(*) as c from events "
            "where day >= date('now', '-13 days') group by day, name order by day asc"
        ).fetchall()
        top_pins_rows = conn.execute(
            "select p.id as id, p.title as title, count(l.user_id) as likes "
            "from pins p left join likes l on l.pin_id = p.id "
            "where p.status = 'published' and (p.is_hidden = 0 or p.is_hidden is null) "
            "group by p.id order by likes desc, p.created_at desc limit 5"
        ).fetchall()
        top_authors_rows = conn.execute(
            "select u.id as id, u.display_name as name, count(p.id) as pins "
            "from users u left join pins p on p.user_id = u.id "
            "group by u.id order by pins desc, u.created_at asc limit 5"
        ).fetchall()
        recent_users_rows = conn.execute(
            "select id, display_name, email, created_at from users order by created_at desc limit 5"
        ).fetchall()

    daily: dict[str, dict[str, int]] = {}
    for r in daily_rows:
        daily.setdefault(r["day"], {})[r["name"]] = r["c"]
    daily_list = [
        {"day": day, "visit": counts.get("visit", 0), "pinView": counts.get("pin_view", 0)}
        for day, counts in sorted(daily.items())
    ]

    return {
        "users": {
            "total": users_total,
            "new7d": users_new_7d,
            "blocked": users_blocked,
            "unverified": users_unverified,
        },
        "pins": {
            "total": pins_total,
            "new7d": pins_new_7d,
            "hidden": pins_hidden,
            "processing": pins_processing,
        },
        "boards": {"total": boards_total},
        "groups": {"total": groups_total, "hidden": groups_hidden},
        "comments": {"total": comments_total, "new7d": comments_new_7d},
        "reportsOpen": reports_open,
        "appealsOpen": appeals_open,
        "likes": likes_total,
        "chats": chats_total,
        "messages": messages_total,
        "jobs": {"queued": jobs_queued, "failed": jobs_failed, "running": jobs_running},
        "events7d": events_7d,
        "visitors7d": visitors_7d,
        "daily": daily_list,
        "topPins": [
            {"id": r["id"], "title": r["title"], "likes": r["likes"]} for r in top_pins_rows
        ],
        "topAuthors": [
            {"id": r["id"], "name": r["name"] or "Пользователь", "pins": r["pins"]}
            for r in top_authors_rows
        ],
        "recentUsers": [
            {
                "id": r["id"],
                "name": r["display_name"] or "Пользователь",
                "email": r["email"],
                "createdAt": _ms(r["created_at"]),
            }
            for r in recent_users_rows
        ],
    }


# --- пользователи ---


def _user_counts(conn: sqlite3.Connection, user_id: str) -> dict:
    return {
        "pins": _count(conn, "select count(*) as c from pins where user_id = ?", (user_id,)),
        "boards": _count(conn, "select count(*) as c from boards where user_id = ?", (user_id,)),
        "comments": _count(
            conn, "select count(*) as c from comments where user_id = ?", (user_id,)
        ),
        "followers": _count(
            conn, "select count(*) as c from follows where followee_id = ?", (user_id,)
        ),
        "following": _count(
            conn, "select count(*) as c from follows where follower_id = ?", (user_id,)
        ),
        "likes": _count(conn, "select count(*) as c from likes where user_id = ?", (user_id,)),
        "groups": _count(
            conn, "select count(*) as c from group_members where user_id = ?", (user_id,)
        ),
        "chats": _count(
            conn, "select count(*) as c from chat_members where user_id = ?", (user_id,)
        ),
    }


def _admin_user_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    counts = _user_counts(conn, row["id"])
    return {
        "id": row["id"],
        "email": row["email"],
        "displayName": row["display_name"] or "Пользователь",
        "avatarUrl": row["avatar_url"] if "avatar_url" in row.keys() else None,
        "isBlocked": bool(row["is_blocked"]),
        "emailVerified": bool(row["email_verified"]),
        "createdAt": _ms(row["created_at"]),
        "counts": counts,
    }


def list_users(q: str = "", status: str = "all", sort: str = "created", limit: int = USERS_PAGE, offset: int = 0) -> dict:
    """Список аккаунтов: поиск по email и имени, фильтр по статусу, сортировка
    из белого списка. Поиск — в Python (кириллица), сортировка — в SQL."""
    order = USER_SORTS.get(sort, USER_SORTS["created"])
    with connection() as conn:
        rows = conn.execute(
            "select u.*, "
            "(select count(*) from pins p where p.user_id = u.id) as pins_count, "
            "(select count(*) from boards b where b.user_id = u.id) as boards_count, "
            "(select count(*) from follows f where f.followee_id = u.id) as followers_count, "
            "(select count(*) from comments c where c.user_id = u.id) as comments_count "
            f"from users u order by {order}"
        ).fetchall()
        wanted = (q or "").strip().lower()
        filtered = []
        for row in rows:
            if status == "blocked" and not row["is_blocked"]:
                continue
            if status == "unverified" and row["email_verified"]:
                continue
            if status == "verified" and not row["email_verified"]:
                continue
            if wanted and wanted not in row["email"].lower() and wanted not in (row["display_name"] or "").lower():
                continue
            filtered.append(row)
        total = len(filtered)
        page = filtered[offset : offset + limit]
        return {"users": [_admin_user_json(conn, r) for r in page], "total": total}


def user_detail(user_id: str) -> dict:
    with connection() as conn:
        row = conn.execute("select * from users where id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "user not found")
        data = _admin_user_json(conn, row)
        recent_pins = conn.execute(
            "select * from pins where user_id = ? order by created_at desc limit 6", (user_id,)
        ).fetchall()
        data["recentPins"] = pins.cards(conn, recent_pins)
        recent_comments = conn.execute(
            "select id, pin_id, text, created_at from comments where user_id = ? "
            "order by created_at desc limit 5",
            (user_id,),
        ).fetchall()
        data["recentComments"] = [
            {
                "id": r["id"],
                "pinId": r["pin_id"],
                "text": r["text"],
                "createdAt": _ms(r["created_at"]),
            }
            for r in recent_comments
        ]
        user_boards = conn.execute(
            "select id, title, is_secret, created_at from boards where user_id = ? "
            "order by created_at desc limit 10",
            (user_id,),
        ).fetchall()
        data["boards"] = [
            {
                "id": r["id"],
                "title": r["title"],
                "isSecret": bool(r["is_secret"]) if "is_secret" in r.keys() else False,
                "createdAt": _ms(r["created_at"]),
            }
            for r in user_boards
        ]
        user_groups = conn.execute(
            "select c.id, c.title, m.role from communities c "
            "join group_members m on m.group_id = c.id where m.user_id = ? "
            "order by c.created_at desc limit 10",
            (user_id,),
        ).fetchall()
        data["groups"] = [
            {"id": r["id"], "title": r["title"], "role": r["role"]} for r in user_groups
        ]
        return data


def user_action(actor: sqlite3.Row, user_id: str, action: str) -> dict:
    """Действия над аккаунтом. Себя банить и удалять нельзя: владелец,
    потерявший доступ к панели, не восстановит её без правки базы."""
    if action not in ("block", "unblock", "verify", "unverify", "delete"):
        raise HTTPException(400, "unknown action")
    if user_id == actor["id"] and action in ("block", "delete"):
        raise HTTPException(400, "cannot act on yourself")
    with connection() as conn:
        row = conn.execute("select * from users where id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "user not found")
        if action == "block":
            conn.execute(
                "update users set is_blocked = 1, session_version = session_version + 1 where id = ?",
                (user_id,),
            )
        elif action == "unblock":
            conn.execute("update users set is_blocked = 0 where id = ?", (user_id,))
        elif action == "verify":
            conn.execute("update users set email_verified = 1 where id = ?", (user_id,))
        elif action == "unverify":
            conn.execute("update users set email_verified = 0 where id = ?", (user_id,))
        elif action == "delete":
            # стирание — тот же каскад, что у самоудаления (erasure.py);
            # аудит пишем до него: после удаления строки пользователя уже нет
            record(actor, "user.delete", "user", user_id, row["email"])
            erasure.erase_account(row)
            return {"ok": True}
    record(actor, f"user.{action}", "user", user_id, row["email"])
    return {"ok": True}


# --- пины ---


def _admin_pin_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    card = pins.pin_json(conn, row)
    author = conn.execute(
        "select display_name, email, is_blocked from users where id = ?", (row["user_id"],)
    ).fetchone()
    return {
        **card,
        "userId": row["user_id"],
        "authorEmail": author["email"] if author else None,
        "authorBlocked": bool(author["is_blocked"]) if author else False,
        "isHidden": bool(row["is_hidden"]) if "is_hidden" in row.keys() else False,
        "status": pins.status_of(row),
        "processingError": (
            row["processing_error"] if "processing_error" in row.keys() else ""
        ) or None,
        "createdAt": _ms(row["created_at"]),
        "commentsCount": _count(
            conn, "select count(*) as c from comments where pin_id = ?", (row["id"],)
        ),
        "reportsCount": _count(
            conn,
            "select count(*) as c from reports where target_type = 'pin' and target_id = ? and status = 'open'",
            (row["id"],),
        ),
    }


def list_pins(q: str = "", status: str = "all", sort: str = "created", limit: int = PINS_PAGE, offset: int = 0) -> dict:
    order = PIN_SORTS.get(sort, PIN_SORTS["created"])
    with connection() as conn:
        rows = conn.execute(
            "select p.*, "
            "(select count(*) from likes l where l.pin_id = p.id) as likes_count, "
            "(select count(*) from board_pins bp where bp.pin_id = p.id) as saves_count, "
            "(select count(*) from comments c where c.pin_id = p.id) as comments_count "
            f"from pins p order by {order}"
        ).fetchall()
        wanted = (q or "").strip().lower()
        filtered = []
        for row in rows:
            if status == "hidden" and not row["is_hidden"]:
                continue
            if status == "visible" and (row["is_hidden"] or pins.status_of(row) != "published"):
                continue
            if status in pins.PIN_STATUSES and pins.status_of(row) != status:
                continue
            if wanted and not (
                wanted in row["title"].lower()
                or wanted in (row["description"] or "").lower()
                or wanted in row["tags"].lower()
                or wanted in row["id"].lower()
            ):
                continue
            filtered.append(row)
        total = len(filtered)
        page = filtered[offset : offset + limit]
        return {"pins": [_admin_pin_json(conn, r) for r in page], "total": total}


def pin_action(actor: sqlite3.Row, pin_id: str, action: str) -> dict:
    if action not in ("hide", "unhide", "delete"):
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None:
            raise HTTPException(404, "pin not found")
        if action == "hide":
            conn.execute("update pins set is_hidden = 1 where id = ?", (pin_id,))
        elif action == "unhide":
            # вернуть = опубликовать: у отклонённого/проверяемого пина одного
            # снятия is_hidden мало, статус тоже надо вернуть в published
            conn.execute(
                "update pins set is_hidden = 0, status = 'published', "
                "published_at = coalesce(published_at, ?) where id = ?",
                (time.time(), pin_id),
            )
            # открытые жалобы на возвращённый пин гасим: иначе порог снова
            # скроет его при следующей жалобе (как в resolve_appeal)
            conn.execute(
                "update reports set status = 'resolved' where target_type = 'pin' "
                "and target_id = ? and status = 'open'",
                (pin_id,),
            )
        elif action == "delete":
            record(actor, "pin.delete", "pin", pin_id, row["title"])
            erasure.erase_pin(row)
            return {"ok": True}
    record(actor, f"pin.{action}", "pin", pin_id, row["title"])
    return {"ok": True}


# --- группы ---


def list_groups(q: str = "", status: str = "all", limit: int = GROUPS_PAGE, offset: int = 0) -> dict:
    with connection() as conn:
        rows = conn.execute(
            "select * from communities order by created_at desc"
        ).fetchall()
        wanted = (q or "").strip().lower()
        filtered = []
        for row in rows:
            if status == "hidden" and not row["is_hidden"]:
                continue
            if status == "visible" and row["is_hidden"]:
                continue
            if wanted and not (
                wanted in row["title"].lower()
                or wanted in (row["description"] or "").lower()
                or wanted in row["id"].lower()
            ):
                continue
            filtered.append(row)
        total = len(filtered)
        page = filtered[offset : offset + limit]
        result = []
        for row in page:
            data = groups.group_json(conn, row)
            data["isHidden"] = bool(row["is_hidden"])
            result.append(data)
        return {"groups": result, "total": total}


def group_action(actor: sqlite3.Row, group_id: str, action: str) -> dict:
    if action not in ("hide", "unhide", "delete"):
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        row = conn.execute(
            "select * from communities where id = ?", (group_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "group not found")
        if action == "hide":
            conn.execute("update communities set is_hidden = 1 where id = ?", (group_id,))
        elif action == "unhide":
            conn.execute("update communities set is_hidden = 0 where id = ?", (group_id,))
        elif action == "delete":
            record(actor, "group.delete", "group", group_id, row["title"])
            conn.execute("delete from communities where id = ?", (group_id,))
            return {"ok": True}
    record(actor, f"group.{action}", "group", group_id, row["title"])
    return {"ok": True}


# --- комментарии ---


def list_comments(q: str = "", limit: int = COMMENTS_PAGE, offset: int = 0) -> dict:
    with connection() as conn:
        rows = conn.execute(
            "select c.*, u.display_name as author_name, u.email as author_email "
            "from comments c left join users u on u.id = c.user_id "
            "order by c.created_at desc"
        ).fetchall()
        wanted = (q or "").strip().lower()
        filtered = [
            r for r in rows if not wanted or wanted in r["text"].lower()
        ]
        total = len(filtered)
        page = filtered[offset : offset + limit]
        return {
            "comments": [
                {
                    "id": r["id"],
                    "pinId": r["pin_id"],
                    "text": r["text"],
                    "createdAt": _ms(r["created_at"]),
                    "author": {
                        "id": r["user_id"],
                        "name": r["author_name"] or "Пользователь",
                        "email": r["author_email"],
                    },
                }
                for r in page
            ],
            "total": total,
        }


def comment_action(actor: sqlite3.Row, comment_id: str, action: str) -> dict:
    if action != "delete":
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        row = conn.execute("select * from comments where id = ?", (comment_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "comment not found")
        # тот же каскад, что у social.delete_comment: лайки и ответы уходят
        conn.execute(
            "delete from comment_likes where comment_id in "
            "(select id from comments where parent_id = ? or id = ?)",
            (comment_id, comment_id),
        )
        conn.execute(
            "delete from comments where parent_id = ? or id = ?", (comment_id, comment_id)
        )
    record(actor, "comment.delete", "comment", comment_id, row["text"][:200])
    return {"ok": True}


# --- задачи ---


def list_jobs(status: str = "all", limit: int = JOBS_PAGE, offset: int = 0) -> dict:
    with connection() as conn:
        where = "" if status == "all" else "where status = ?"
        args: tuple = () if status == "all" else (status,)
        total = _count(conn, f"select count(*) as c from jobs {where}", args)
        rows = conn.execute(
            f"select * from jobs {where} order by created_at desc limit ? offset ?",
            (*args, limit, offset),
        ).fetchall()
        return {
            "jobs": [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "status": r["status"],
                    "attempts": r["attempts"],
                    "maxAttempts": r["max_attempts"],
                    "lastError": r["last_error"],
                    "runAt": _ms(r["run_at"]),
                    "createdAt": _ms(r["created_at"]),
                    "updatedAt": _ms(r["updated_at"]),
                }
                for r in rows
            ],
            "total": total,
        }


def job_action(actor: sqlite3.Row, job_id: str, action: str) -> dict:
    if action not in ("retry", "cancel", "delete"):
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "job not found")
        if action == "retry":
            conn.execute(
                "update jobs set status = 'queued', attempts = 0, run_at = ?, updated_at = ? where id = ?",
                (time.time(), time.time(), job_id),
            )
        elif action == "cancel":
            conn.execute(
                "update jobs set status = 'failed', last_error = 'отменена администратором', updated_at = ? where id = ?",
                (time.time(), job_id),
            )
        elif action == "delete":
            conn.execute("delete from jobs where id = ?", (job_id,))
    record(actor, f"job.{action}", "job", job_id, row["kind"])
    return {"ok": True}


# --- система ---


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def system_info() -> dict:
    """Состояние окружения без секретов: ключи показываем только фактом
    «задан/не задан», значения наружу не уходят никогда."""
    with connection() as conn:
        migrations_applied = conn.execute(
            "select count(*) as c from schema_migrations"
        ).fetchone()["c"]
        jobs_by_status = {
            r["status"]: r["c"]
            for r in conn.execute(
                "select status, count(*) as c from jobs group by status"
            ).fetchall()
        }
    db_size = 0
    try:
        db_size = DB_PATH.stat().st_size
    except OSError:
        pass
    uploads_dir = DATA_DIR / "uploads"
    uploads_count = 0
    uploads_size = 0
    try:
        for entry in uploads_dir.iterdir():
            if entry.is_file():
                uploads_count += 1
                try:
                    uploads_size += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    vectors_count = len(vector_store.items)
    return {
        "env": os.environ.get("PINLY_ENV", "").strip().lower() or "development",
        "ownerConfigured": bool(os.environ.get("PINLY_OWNER_EMAIL", "").strip()),
        "mail": {
            "transport": mail.transport(),
            "configured": mail.configured(),
            "verificationRequired": accounts.email_verification_required(),
        },
        "embeddings": {
            # backend/model/dim/runtime — какие векторы сейчас считаются:
            # локальный ruCLIP или (legacy) платный шлюз
            **embeddings_status(),
            "vectors": vectors_count,
            "imageVectors": vector_store.count("image"),
            "textVectors": vector_store.count("text"),
        },
        "nemotron": {"enabled": nemotron_enabled()},
        "textModeration": local_text_moderation.status(),
        "jobs": {
            "enabled": jobs.enabled(),
            "inline": jobs.inline(),
            "byStatus": jobs_by_status,
        },
        "storage": {
            "dataDir": str(DATA_DIR),
            "dbBytes": db_size,
            "uploadsCount": uploads_count,
            "uploadsBytes": uploads_size,
            "cacheBytes": _dir_size(WEB_ROOT / ".cache"),
        },
        "migrations": migrations_applied,
        "rateLimitDisabled": os.environ.get("PINLY_DISABLE_RATE_LIMIT") == "1",
    }
