# Реакции «вдохновило» и «полезно» поверх лайка. Лайк («нравится») остаётся в
# likes: лента, вкус и уведомления завязаны на него. Здесь — таблица
# pin_reactions (user_id, pin_id, kind): человек может поставить каждую из
# реакций, но не дважды одну и ту же.
#
# pin_id, как и в likes, без FK: реакции ставят и на внешние пины.

import sqlite3
import time

from .db import connection

KINDS = ("inspired", "useful", "want")


def summary(pin_id: str, viewer_id: str | None) -> dict:
    """Счётчики по каждой реакции и то, что поставил сам зритель."""
    with connection() as conn:
        rows = conn.execute(
            "select kind, count(*) as c from pin_reactions where pin_id = ? group by kind",
            (pin_id,),
        ).fetchall()
        mine: set[str] = set()
        if viewer_id:
            mine = {
                r["kind"]
                for r in conn.execute(
                    "select kind from pin_reactions where pin_id = ? and user_id = ?",
                    (pin_id, viewer_id),
                ).fetchall()
            }
    found = {r["kind"]: r["c"] for r in rows}
    return {
        "counts": {kind: found.get(kind, 0) for kind in KINDS},
        "mine": [kind for kind in KINDS if kind in mine],
    }


def add(user_id: str, pin_id: str, kind: str) -> bool:
    """True, если реакция поставлена сейчас (а не была уже)."""
    with connection() as conn:
        cur = conn.execute(
            "insert or ignore into pin_reactions (user_id, pin_id, kind, created_at) values (?, ?, ?, ?)",
            (user_id, pin_id, kind, time.time()),
        )
        return cur.rowcount == 1


def remove(user_id: str, pin_id: str, kind: str) -> None:
    with connection() as conn:
        conn.execute(
            "delete from pin_reactions where user_id = ? and pin_id = ? and kind = ?",
            (user_id, pin_id, kind),
        )


# --- чистка (вызывается из erasure.py) ---


def remove_pin_rows(conn: sqlite3.Connection, pin_id: str) -> None:
    conn.execute("delete from pin_reactions where pin_id = ?", (pin_id,))


def remove_rows_of_user_pins(conn: sqlite3.Connection, user_id: str) -> None:
    """Чужие реакции под своими пинами. Свои реакции уйдут каскадом по users."""
    conn.execute(
        "delete from pin_reactions where pin_id in (select id from pins where user_id = ?)",
        (user_id,),
    )
