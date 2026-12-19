# Экспорт данных аккаунта — право на переносимость по 152-ФЗ.
#
# Отдаём ровно то, что человек сам создал: профиль, пины, доски, комментарии,
# лайки, реакции, подписки, группы. Чего здесь нет и почему:
#  * пароль и его хеш — не персональные данные пользователя в обиходном смысле,
#    а секрет аутентификации; выгружать его незачем и небезопасно;
#  * чужие данные (комментарии других под моими пинами, лайки других) —
#    это персональные данные третьих лиц;
#  * события (events) — обезличенные суточные хеши посетителя, к аккаунту
#    не привязаны.
#
# Формат: один JSON-объект. Плоский и самодостаточный, чтобы человек мог
# открыть его в любом редакторе или загрузить в другую систему.

import json
import sqlite3
import time

from .db import connection

EXPORT_VERSION = 1


def _rows(conn: sqlite3.Connection, query: str, args: tuple = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(query, args).fetchall()]


def build_export(user: sqlite3.Row) -> dict:
    """Собрать выгрузку для пользователя. Читает только свои строки."""
    uid = user["id"]
    with connection() as conn:
        profile = {
            "id": uid,
            "email": user["email"],
            "displayName": user["display_name"] or "",
            "avatarUrl": user["avatar_url"] if "avatar_url" in user.keys() else None,
            "createdAt": int(user["created_at"] * 1000),
        }

        pins = _rows(
            conn,
            "select id, title, description, category, tags, width, height, "
            "file, source_url, created_at from pins where user_id = ? "
            "order by created_at asc",
            (uid,),
        )
        for pin in pins:
            # tags в базе — JSON-строка; в выгрузке это массив, чтобы
            # потребителю не пришлось знать нашу схему.
            try:
                pin["tags"] = json.loads(pin.get("tags") or "[]")
            except ValueError:
                pin["tags"] = []
            pin["createdAt"] = int((pin.pop("created_at") or 0) * 1000)
            pin.pop("file", None)  # имя файла на нашем диске, не данные человека
            if "source_url" in pin:
                pin["sourceUrl"] = pin.pop("source_url")

        boards = _rows(
            conn,
            "select id, title, is_secret, created_at from boards where user_id = ? "
            "order by created_at asc",
            (uid,),
        )
        for board in boards:
            board["isSecret"] = bool(board.pop("is_secret"))
            board["createdAt"] = int((board.pop("created_at") or 0) * 1000)
            board["pins"] = [
                {"pinId": r["pin_id"], "addedAt": int((r["added_at"] or 0) * 1000)}
                for r in conn.execute(
                    "select pin_id, added_at from board_pins where board_id = ? "
                    "order by added_at asc",
                    (board["id"],),
                ).fetchall()
            ]

        comments = _rows(
            conn,
            "select id, pin_id, parent_id, text, created_at from comments "
            "where user_id = ? order by created_at asc",
            (uid,),
        )
        for c in comments:
            c["pinId"] = c.pop("pin_id")
            c["parentId"] = c.pop("parent_id")
            c["createdAt"] = int((c.pop("created_at") or 0) * 1000)

        likes = [
            {"pinId": r["pin_id"], "createdAt": int((r["created_at"] or 0) * 1000)}
            for r in conn.execute(
                "select pin_id, created_at from likes where user_id = ? "
                "order by created_at asc",
                (uid,),
            ).fetchall()
        ]

        reactions = [
            {
                "pinId": r["pin_id"],
                "kind": r["kind"],
                "createdAt": int((r["created_at"] or 0) * 1000),
            }
            for r in conn.execute(
                "select pin_id, kind, created_at from pin_reactions where user_id = ? "
                "order by created_at asc",
                (uid,),
            ).fetchall()
        ]

        following = [
            {"userId": r["followee_id"], "createdAt": int((r["created_at"] or 0) * 1000)}
            for r in conn.execute(
                "select followee_id, created_at from follows where follower_id = ? "
                "order by created_at asc",
                (uid,),
            ).fetchall()
        ]
        followers = [
            {"userId": r["follower_id"], "createdAt": int((r["created_at"] or 0) * 1000)}
            for r in conn.execute(
                "select follower_id, created_at from follows where followee_id = ? "
                "order by created_at asc",
                (uid,),
            ).fetchall()
        ]

        groups = [
            {"groupId": r["group_id"], "role": r["role"], "joinedAt": int((r["joined_at"] or 0) * 1000)}
            for r in conn.execute(
                "select group_id, role, joined_at from group_members where user_id = ? "
                "order by joined_at asc",
                (uid,),
            ).fetchall()
        ]

        search_history = [
            {
                "kind": r["kind"],
                "query": r["query"],
                "category": r["category"],
                "createdAt": int((r["created_at"] or 0) * 1000),
                "lastUsedAt": int((r["last_used_at"] or 0) * 1000),
                "uses": int(r["uses"] or 1),
            }
            for r in conn.execute(
                "select kind, query, category, uses, created_at, last_used_at "
                "from search_history where user_id = ? order by created_at asc",
                (uid,),
            ).fetchall()
        ]

        wbchat_link = conn.execute(
            "select chat_id, created_at from wbchat_links where user_id = ?", (uid,)
        ).fetchone()

    return {
        "exportVersion": EXPORT_VERSION,
        "generatedAt": int(time.time() * 1000),
        "profile": profile,
        "pins": pins,
        "boards": boards,
        "comments": comments,
        "likes": likes,
        "reactions": reactions,
        "following": following,
        "followers": followers,
        "groups": groups,
        # история поиска: без векторов, только то, что человек сам искал
        "searchHistory": search_history,
        # привязка мессенджера — персональные данные: человек вправе видеть,
        # к какому чату привязан аккаунт
        "wbchat": (
            {
                "linked": True,
                "chatId": int(wbchat_link["chat_id"]),
                "linkedAt": int((wbchat_link["created_at"] or 0) * 1000),
            }
            if wbchat_link is not None
            else {"linked": False}
        ),
    }
