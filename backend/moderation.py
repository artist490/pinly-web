# Модерация: таблица reports — жалобы вошедших пользователей, решения по ним
# и флаги скрытия (pins.is_hidden, users.is_blocked).
#
# Жалоба — не событие из events.py, а объект со статусом: у неё есть автор,
# цель и вердикт. Событие report для анонимов остаётся как было — это счётчик,
# а не очередь.
#
# Скрытие мягкое: пин перестаёт существовать для всех выборок, но строка и
# файлы остаются — решение обратимо, в отличие от erase_pin. Бан работает так
# же: аккаунт не входит, сессия не признаётся, но данные на месте (152-ФЗ
# стирание — отдельная процедура по запросу пользователя, не модератора).

import sqlite3
import time
import uuid

from fastapi import HTTPException

from . import pins, wbchat
from .db import connection

TARGET_TYPES = ("pin", "board", "user", "group")
REASONS = ("spam", "copyright", "offensive")
REPORTS_PAGE = 100
# жалоб от разных людей, после которых пин скрывается до решения модератора
HIDE_THRESHOLD = 3


def create_report(me_id: str, target_type: str, target_id: str, reason: str) -> str:
    if target_type not in TARGET_TYPES:
        raise HTTPException(400, "unknown target")
    if reason not in REASONS:
        raise HTTPException(400, "unknown reason")
    if not target_id or len(target_id) > 128:
        raise HTTPException(400, "invalid target_id")
    report_id = str(uuid.uuid4())
    with connection() as conn:
        # дедуп: один открытый отчёт от человека на цель — повторный клик
        # по «Пожаловаться» не плодит очередь из одинаковых строк
        dup = conn.execute(
            "select 1 from reports where reporter_id = ? and target_type = ? "
            "and target_id = ? and status = 'open'",
            (me_id, target_type, target_id),
        ).fetchone()
        if dup is not None:
            raise HTTPException(409, "already reported")
        conn.execute(
            "insert into reports (id, reporter_id, target_type, target_id, reason, created_at) "
            "values (?, ?, ?, ?, ?, ?)",
            (report_id, me_id, target_type, target_id, reason, time.time()),
        )
        # порог жалоб: несколько человек из разных аккаунтов — сильный сигнал,
        # один жалобщик (даже нечестный) пин не скрывает. Скрытие мягкое и
        # обратимое: апелляцией или вердиктом «Отклонить» возвращается.
        if target_type == "pin":
            distinct = conn.execute(
                "select count(distinct reporter_id) as c from reports "
                "where target_type = 'pin' and target_id = ? and status = 'open' "
                "and reporter_id is not null",
                (target_id,),
            ).fetchone()["c"]
            if distinct >= HIDE_THRESHOLD:
                visible = conn.execute(
                    "select 1 from pins where id = ? and status = 'published' and is_hidden = 0",
                    (target_id,),
                ).fetchone()
                if visible is not None:
                    conn.execute("update pins set is_hidden = 1 where id = ?", (target_id,))
                    # строка в очереди с auto_review: админ видит причину скрытия
                    conn.execute(
                        "insert into reports (id, reporter_id, target_type, target_id, reason, "
                        "status, created_at, auto_review, detail) "
                        "values (?, null, 'pin', ?, 'offensive', 'open', ?, 1, ?)",
                        (str(uuid.uuid4()), target_id, time.time(),
                         f"скрыт автоматически: {HIDE_THRESHOLD} жалоб от разных пользователей"),
                    )
    # после коммита: бот не должен писать в очередь, пока транзакция открыта
    wbchat.notify_admins(
        f"Новая жалоба: {target_type} {target_id}\nПричина: {reason}",
        {"inline_keyboard": [[{"text": "Открыть жалобы", "callback_data": "adm:reports"}]]},
    )
    return report_id


def open_reports(limit: int = REPORTS_PAGE) -> list[dict]:
    """Очередь открытых жалоб: кто, на что и за что. Идентичность жалобщика
    панели не нужна — решение принимается по цели и причине."""
    with connection() as conn:
        rows = conn.execute(
            "select * from reports where status = 'open' order by created_at desc limit ?",
            (limit,),
        ).fetchall()
        return [report_json(conn, row) for row in rows]


def report_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    target: dict = {}
    if row["target_type"] == "pin":
        pin_row = pins.row_by_id(conn, row["target_id"])
        target = {
            "title": pin_row["title"] if pin_row else None,
            "exists": pin_row is not None,
            "hidden": bool(pin_row["is_hidden"]) if pin_row else False,
            "status": pins.status_of(pin_row) if pin_row else None,
        }
    elif row["target_type"] == "user":
        user = conn.execute(
            "select display_name, is_blocked from users where id = ?", (row["target_id"],)
        ).fetchone()
        target = {
            "title": (user["display_name"] if user else None) or "Пользователь",
            "exists": user is not None,
            "hidden": bool(user["is_blocked"]) if user else False,
        }
    elif row["target_type"] == "group":
        group = conn.execute(
            "select title, is_hidden from communities where id = ?", (row["target_id"],)
        ).fetchone()
        target = {
            "title": group["title"] if group else None,
            "exists": group is not None,
            "hidden": bool(group["is_hidden"]) if group else False,
        }
    else:  # board
        board = conn.execute(
            "select title from boards where id = ?", (row["target_id"],)
        ).fetchone()
        target = {"title": board["title"] if board else None, "exists": board is not None}
    keys = row.keys()
    return {
        "id": row["id"],
        "targetType": row["target_type"],
        "targetId": row["target_id"],
        "reason": row["reason"],
        "createdAt": int(row["created_at"] * 1000),
        "target": target,
        # авто-ревью: жалоба от системы, а не от пользователя. Бейдж рисуется
        # в очереди, detail поясняет вердикт модели человеку
        "autoReview": bool(row["auto_review"]) if "auto_review" in keys else False,
        "detail": row["detail"] if "detail" in keys else None,
    }


def resolve_report(me_id: str, report_id: str, action: str) -> dict:
    """Вердикт: hide_pin — скрыть пин, ban_user — заблокировать владельца
    цели (для жалобы на пользователя — самого), dismiss — отклонить."""
    actions = {"dismiss", "hide_pin", "ban_user"}
    if action not in actions:
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        report = conn.execute("select * from reports where id = ?", (report_id,)).fetchone()
        if report is None:
            raise HTTPException(404, "report not found")
        # вердикт выносится один раз: повтор по уже решённой жалобе — гонка
        # двух админов, а не новое решение
        if report["status"] != "open":
            raise HTTPException(409, "already resolved")
        if action == "hide_pin":
            if report["target_type"] != "pin":
                raise HTTPException(400, "not a pin report")
            conn.execute("update pins set is_hidden = 1 where id = ?", (report["target_id"],))
        elif action == "ban_user":
            banned = _user_to_ban(conn, report)
            if banned is None:
                raise HTTPException(404, "target user not found")
            if banned == me_id:
                raise HTTPException(400, "cannot ban yourself")
            # бан поднимает и поколение сессий: is_blocked закрывает доступ
            # сразу, а session_version не даёт вернуться, даже если флаг
            # is_blocked когда-нибудь снимут вручную
            conn.execute(
                "update users set is_blocked = 1, session_version = session_version + 1"
                " where id = ?",
                (banned,),
            )
        elif action == "dismiss" and report["auto_review"] and report["target_type"] == "pin":
            # человек отверг вердикт машины — пин возвращается: снять и
            # скрытие, и статус отклонения/проверки, иначе авто-цензура
            # была бы необратимой без правки базы
            conn.execute(
                "update pins set is_hidden = 0, status = 'published', "
                "published_at = coalesce(published_at, ?) where id = ?",
                (time.time(), report["target_id"]),
            )
        conn.execute("update reports set status = 'resolved' where id = ?", (report_id,))
        return {"ok": True}


def _user_to_ban(conn: sqlite3.Connection, report: sqlite3.Row) -> str | None:
    """Кого банить по жалобе: владельца пина, владельца доски или самого
    пользователя. Внешние пины (ov-…) владельца не имеют — банить некого."""
    target_id = report["target_id"]
    if report["target_type"] == "user":
        return target_id
    if report["target_type"] == "pin":
        return pins.owner_id_of(conn, target_id)
    if report["target_type"] == "group":
        row = conn.execute(
            "select owner_id from communities where id = ?", (target_id,)
        ).fetchone()
        return row["owner_id"] if row else None
    row = conn.execute("select user_id from boards where id = ?", (target_id,)).fetchone()
    return row["user_id"] if row else None


# --- чистка (вызывается из erasure.py) ---


def remove_user_rows(conn: sqlite3.Connection, user_id: str) -> None:
    """Свои жалобы уходят с аккаунтом; жалобы на стёртые цели остаются —
    по ним видно, что цель удалили сами."""
    conn.execute("delete from reports where reporter_id = ?", (user_id,))


# --- апелляции ---
#
# Автор скрытого пина оспаривает решение. Апелляция одна на пин: повторная —
# та же просьба, а не новый кейс. «Восстановить» снимает скрытие и закрывает
# открытые жалобы на пин (иначе порог снова скроет его сразу после возврата).


def file_appeal(me_id: str, pin_id: str, text: str) -> dict:
    if not pin_id or len(pin_id) > 128:
        raise HTTPException(400, "invalid pin_id")
    text = (text or "").strip()[:1000]
    with connection() as conn:
        pin = conn.execute(
            "select user_id, is_hidden, status from pins where id = ?", (pin_id,)
        ).fetchone()
        if pin is None:
            raise HTTPException(404, "pin not found")
        if pin["user_id"] != me_id:
            # чужой пин оспаривать нельзя: апелляция — право автора
            raise HTTPException(403, "not your pin")
        # оспаривать можно и отклонённый цензурой пин: у него is_hidden=1
        # выставляется тем же проходом, но статус — главное условие
        if not pin["is_hidden"] and pins.status_of(pin) not in ("rejected", "needs_review"):
            raise HTTPException(400, "pin is not hidden")
        existing = conn.execute("select id from appeals where pin_id = ?", (pin_id,)).fetchone()
        if existing is not None:
            raise HTTPException(409, "already appealed")
        appeal_id = str(uuid.uuid4())
        conn.execute(
            "insert into appeals (id, pin_id, user_id, text, created_at) values (?, ?, ?, ?, ?)",
            (appeal_id, pin_id, me_id, text, time.time()),
        )
    wbchat.notify_admins(
        f"Новая апелляция: пин {pin_id}",
        {"inline_keyboard": [[{"text": "Открыть апелляции", "callback_data": "adm:appeals"}]]},
    )
    return {"id": appeal_id, "pinId": pin_id, "status": "open"}


def open_appeals(limit: int = 100) -> list[dict]:
    """Очередь апелляций для панели: кто, что и почему считает ошибкой."""
    with connection() as conn:
        rows = conn.execute(
            "select * from appeals where status = 'open' order by created_at desc limit ?",
            (limit,),
        ).fetchall()
        return [appeal_json(conn, r) for r in rows]


def appeal_json(conn: sqlite3.Connection, r: sqlite3.Row) -> dict:
    user = conn.execute("select display_name from users where id = ?", (r["user_id"],)).fetchone()
    pin = conn.execute("select title, is_hidden, status from pins where id = ?", (r["pin_id"],)).fetchone()
    return {
        "id": r["id"],
        "pinId": r["pin_id"],
        "pinTitle": (pin["title"] if pin else "") or "",
        "author": (user["display_name"] if user else "") or "Пользователь",
        "text": r["text"],
        "status": r["status"],
        # миллисекунды, как в report_json: клиент ждёт один формат времени
        "createdAt": int(r["created_at"] * 1000),
    }


def resolve_appeal(me_id: str, appeal_id: str, action: str) -> dict:
    """Вердикт по апелляции: restore — пин возвращается и жалобы на него
    гаснут; keep — скрытие остаётся. Решение одно: повтор — гонка админов."""
    if action not in ("restore", "keep"):
        raise HTTPException(400, "unknown action")
    with connection() as conn:
        appeal = conn.execute("select * from appeals where id = ?", (appeal_id,)).fetchone()
        if appeal is None:
            raise HTTPException(404, "appeal not found")
        if appeal["status"] != "open":
            raise HTTPException(409, "already resolved")
        if action == "restore":
            conn.execute(
                "update pins set is_hidden = 0, status = 'published', "
                "published_at = coalesce(published_at, ?) where id = ?",
                (time.time(), appeal["pin_id"]),
            )
            # жалобы, по которым пин скрыт, больше не открыты: иначе порог
            # и очередь показывали бы нерелевантный сигнал
            conn.execute(
                "update reports set status = 'resolved' where target_type = 'pin' "
                "and target_id = ? and status = 'open'",
                (appeal["pin_id"],),
            )
        conn.execute(
            "update appeals set status = ?, resolved_at = ? where id = ?",
            ("restored" if action == "restore" else "kept", time.time(), appeal_id),
        )
        return {"ok": True}
