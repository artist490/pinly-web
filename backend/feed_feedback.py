# -*- coding: utf-8 -*-
"""Обратная связь по ленте: «меньше такого» — минус-сигнал для подбора.

Храним только пару (пользователь, пин) без текста: в профиле вкуса id
исключаются из персональной выдачи, а при удалении аккаунта стираются
вместе с остальными персональными данными.
"""

from __future__ import annotations

import sqlite3
import time

KINDS = ("less",)
MAX_FEEDBACK = 500


def add(
    conn: sqlite3.Connection,
    user_id: str,
    pin_id: str,
    kind: str = "less",
    now: float | None = None,
) -> None:
    ts = time.time() if now is None else float(now)
    conn.execute(
        "insert into feed_feedback (user_id, pin_id, kind, created_at) "
        "values (?, ?, ?, ?) "
        "on conflict(user_id, pin_id) do update set kind = excluded.kind, "
        "created_at = excluded.created_at",
        (user_id, pin_id, kind, ts),
    )
    # Старые сигналы сверх лимита не нужны: профиль читает только последние.
    conn.execute(
        "delete from feed_feedback where user_id = ? and pin_id not in ("
        "select pin_id from feed_feedback where user_id = ? "
        "order by created_at desc limit ?)",
        (user_id, user_id, MAX_FEEDBACK),
    )


def less_ids(conn: sqlite3.Connection, user_id: str, limit: int = MAX_FEEDBACK) -> list[str]:
    rows = conn.execute(
        "select pin_id from feed_feedback where user_id = ? and kind = 'less' "
        "order by created_at desc limit ?",
        (user_id, max(1, min(int(limit or MAX_FEEDBACK), MAX_FEEDBACK))),
    ).fetchall()
    return [r["pin_id"] for r in rows]


def remove_all(conn: sqlite3.Connection, user_id: str) -> int:
    cursor = conn.execute("delete from feed_feedback where user_id = ?", (user_id,))
    return cursor.rowcount if cursor.rowcount > 0 else 0


def remove_user_rows(conn: sqlite3.Connection, user_id: str) -> int:
    """Удалить сигналы пользователя (вызывается из erasure.erase_account)."""
    return remove_all(conn, user_id)
