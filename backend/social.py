# Соцблок: подписки, комментарии и публичные профили (таблицы follows, comments).
#
# Email пользователей наружу не отдаётся никогда — только имя и аватар.
# Секретные доски (boards.is_secret) не видны никому, кроме владельца: для
# чужих их не существует, а не «доступ запрещён».

import json
import logging
import re
import sqlite3
import time
import uuid

from fastapi import HTTPException

from . import boards, local_text_moderation, pins
from .db import connection

log = logging.getLogger("pinly.social")

MAX_COMMENT_LEN = 1000
COMMENTS_PAGE = 200
SUBSCRIPTIONS_PINS = 40
SUBSCRIPTIONS_BOARDS = 20


def require_user(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    row = conn.execute("select * from users where id = ?", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "user not found")
    return row


def profile_json(conn: sqlite3.Connection, row: sqlite3.Row, viewer_id: str | None) -> dict:
    """Публичная карточка профиля: цифры и имя, никаких персональных полей.

    Пять счётчиков снимаются одним запросом: профиль открывают часто, а
    каждый отдельный count — лишний round-trip к SQLite.
    """
    uid = row["id"]
    stats = conn.execute(
        "select "
        "(select count(*) from pins where user_id = ? and "
        f"{pins.visible_clause()}) as pins_count, "
        "(select count(*) from boards where user_id = ? and (is_secret = 0 or is_secret is null)) as boards_count, "
        "(select count(*) from follows where followee_id = ?) as followers, "
        "(select count(*) from follows where follower_id = ?) as following, "
        "(select count(*) from follows where follower_id = ? and followee_id = ?) as is_following, "
        "(select count(*) from comments where user_id = ?) as comments_count, "
        "(select count(*) from user_blocks where blocker_id = ? and blocked_id = ?) as is_blocked",
        (uid, uid, uid, uid, viewer_id or "", uid, uid, viewer_id or "", uid),
    ).fetchone()
    pins_count = stats["pins_count"]
    followers = stats["followers"]
    badges: list[dict] = []
    if pins_count >= 1:
        badges.append({"id": "author", "label": "Автор"})
    if pins_count >= 10:
        badges.append({"id": "master", "label": "Мастер"})
    if followers >= 10:
        badges.append({"id": "popular", "label": "Популярный автор"})
    if stats["comments_count"] >= 10:
        badges.append({"id": "conversationalist", "label": "Активный комментатор"})
    is_blocked_by_me = (
        bool(stats["is_blocked"]) if viewer_id and viewer_id != uid else False
    )
    return {
        "id": uid,
        # e-mail наружу не отдаём никогда — только имя, которое человек
        # ввёл сам (или «Пользователь», если имени нет)
        "displayName": row["display_name"] or "Пользователь",
        "avatarUrl": row["avatar_url"] if "avatar_url" in row.keys() else None,
        "pinsCount": pins_count,
        "boardsCount": stats["boards_count"],
        "followers": followers,
        "following": stats["following"],
        "isFollowing": bool(stats["is_following"]) if viewer_id else False,
        "isSelf": viewer_id == uid,
        "isBlockedByMe": is_blocked_by_me,
        "badges": badges,
        "createdAt": int(row["created_at"] * 1000),
    }


def profile(user_id: str, viewer_id: str | None) -> dict:
    with connection() as conn:
        return profile_json(conn, require_user(conn, user_id), viewer_id)


def user_pins(user_id: str, limit: int | None = None) -> list[dict]:
    with connection() as conn:
        require_user(conn, user_id)
        return pins.cards(conn, pins.pins_of_user(conn, user_id, limit))


def user_boards(user_id: str) -> list[dict]:
    with connection() as conn:
        require_user(conn, user_id)
        return boards.list_public(conn, user_id)


# --- подписки ---
# Счётчики подписчиков/подписок и признак «подписан ли зритель» считаются
# одним запросом в profile_json: отдельные хелперы на каждый count были
# лишними round-trip'ами к SQLite на каждый показ профиля.


def is_blocked_between(conn: sqlite3.Connection, a: str, b: str) -> bool:
    """Блокировка в любую сторону между двумя пользователями."""
    if a == b:
        return False
    row = conn.execute(
        "select 1 from user_blocks where (blocker_id = ? and blocked_id = ?) "
        "or (blocker_id = ? and blocked_id = ?) limit 1",
        (a, b, b, a),
    ).fetchone()
    return row is not None


def block_user(me_id: str, user_id: str) -> None:
    if me_id == user_id:
        raise HTTPException(400, "cannot block yourself")
    with connection() as conn:
        require_user(conn, user_id)
        conn.execute(
            "insert or ignore into user_blocks (blocker_id, blocked_id, created_at) "
            "values (?, ?, ?)",
            (me_id, user_id, time.time()),
        )
        conn.execute(
            "delete from follows where (follower_id = ? and followee_id = ?) "
            "or (follower_id = ? and followee_id = ?)",
            (me_id, user_id, user_id, me_id),
        )


def unblock_user(me_id: str, user_id: str) -> None:
    if me_id == user_id:
        raise HTTPException(400, "cannot unblock yourself")
    with connection() as conn:
        require_user(conn, user_id)
        conn.execute(
            "delete from user_blocks where blocker_id = ? and blocked_id = ?",
            (me_id, user_id),
        )


def follow(me_id: str, user_id: str) -> None:
    with connection() as conn:
        if me_id == user_id:
            raise HTTPException(400, "cannot follow yourself")
        require_user(conn, user_id)
        if is_blocked_between(conn, me_id, user_id):
            raise HTTPException(403, "blocked")
        conn.execute(
            "insert or ignore into follows (follower_id, followee_id, created_at) values (?, ?, ?)",
            (me_id, user_id, time.time()),
        )


def unfollow(me_id: str, user_id: str) -> None:
    with connection() as conn:
        conn.execute(
            "delete from follows where follower_id = ? and followee_id = ?", (me_id, user_id)
        )


def subscriptions_feed(me_id: str) -> dict:
    """Загрузки пользователей, на которых подписан + их публичные доски,
    посты-подборки и лента активности."""
    with connection() as conn:
        ids = [
            r["followee_id"]
            for r in conn.execute(
                "select followee_id from follows where follower_id = ?", (me_id,)
            ).fetchall()
        ]
        if not ids:
            return {"pins": [], "boards": [], "posts": [], "activity": []}
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"select * from pins where user_id in ({placeholders}) "
            "and status = 'published' and (is_hidden = 0 or is_hidden is null) "
            "order by created_at desc limit ?",
            [*ids, SUBSCRIPTIONS_PINS],
        ).fetchall()

        actors: dict[str, dict] = {}

        def actor_of(user_id: str) -> dict:
            if user_id not in actors:
                u = conn.execute(
                    "select display_name, avatar_url from users where id = ?", (user_id,)
                ).fetchone()
                actors[user_id] = {
                    "id": user_id,
                    "name": (u["display_name"] if u else None) or "Пользователь",
                    "avatarUrl": u["avatar_url"] if u else None,
                }
            return actors[user_id]

        post_rows = conn.execute(
            f"select * from boards where user_id in ({placeholders}) "
            "and (is_secret = 0 or is_secret is null) and posted_at is not null "
            "order by posted_at desc limit 10",
            ids,
        ).fetchall()
        posts: list[dict] = []
        for b in post_rows:
            data = boards.board_json(conn, b)
            data["owner"] = actor_of(b["user_id"])
            posts.append(data)

        activity: list[dict] = []
        for r in rows:
            at = r["published_at"] or r["created_at"]
            activity.append(
                {
                    "actor": actor_of(r["user_id"]),
                    "kind": "pin",
                    "pinId": r["id"],
                    "pinTitle": r["title"],
                    "boardId": None,
                    "boardTitle": None,
                    "at": int(at * 1000),
                }
            )

        save_rows = conn.execute(
            f"select bp.pin_id, bp.pin_data, bp.added_at, b.id as board_id, "
            f"b.title as board_title, b.user_id as owner_id "
            f"from board_pins bp join boards b on b.id = bp.board_id "
            f"where b.user_id in ({placeholders}) "
            f"and (b.is_secret = 0 or b.is_secret is null) "
            f"order by bp.added_at desc limit 50",
            ids,
        ).fetchall()
        title_cache: dict[str, str | None] = {}
        for s in save_rows:
            pin_id = s["pin_id"]
            title: str | None = None
            pin_row = conn.execute(
                "select title from pins where id = ?", (pin_id,)
            ).fetchone()
            if pin_row is not None:
                title = pin_row["title"]
            else:
                try:
                    parsed = json.loads(s["pin_data"] or "{}")
                    if isinstance(parsed, dict):
                        title = parsed.get("title")
                except (ValueError, TypeError):
                    title = None
            activity.append(
                {
                    "actor": actor_of(s["owner_id"]),
                    "kind": "save",
                    "pinId": pin_id,
                    "pinTitle": title,
                    "boardId": s["board_id"],
                    "boardTitle": s["board_title"],
                    "at": int(s["added_at"] * 1000),
                }
            )

        for b in post_rows:
            activity.append(
                {
                    "actor": actor_of(b["user_id"]),
                    "kind": "board_post",
                    "pinId": None,
                    "pinTitle": None,
                    "boardId": b["id"],
                    "boardTitle": b["title"],
                    "at": int(b["posted_at"] * 1000),
                }
            )
        activity.sort(key=lambda item: item["at"], reverse=True)

        return {
            "pins": pins.cards(conn, rows),
            "boards": boards.recent_public_boards(conn, ids, SUBSCRIPTIONS_BOARDS),
            "posts": posts,
            "activity": activity[:15],
        }


# --- упоминания @имя ---

MENTION_RE = re.compile(r"@([A-Za-zА-Яа-яЁё0-9_]+)")
MAX_MENTIONS = 5


def _mention_tokens(text: str) -> list[str]:
    """Токены @имя длиной от 2 символов, без повторов, в порядке появления."""
    seen: set[str] = set()
    out: list[str] = []
    for token in MENTION_RE.findall(text or ""):
        if len(token) < 2:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(token)
    return out


def _user_mention_keys(display_name: str | None) -> tuple[str, str]:
    """Полное имя и первое слово — оба lower() считаются в Python: SQLite
    lower() понимает только латиницу."""
    full = (display_name or "").strip().lower()
    first = full.split()[0] if full else ""
    return full, first


def _mention_name_tokens(display_name: str | None) -> list[str]:
    """Варианты @токена для имени: первое слово, а если в нём есть знаки вне
    [\\w] — ещё и он же без них (в @токене допустимы только буквы/цифры/_).
    «Анна-Мария» тогда находится и как @АннаМария, и по полному имени."""
    full, first = _user_mention_keys(display_name)
    if not full:
        return []
    tokens = [full, first]
    cleaned = re.sub(r"[^a-zа-яё0-9_]", "", first)
    if cleaned and cleaned not in tokens:
        tokens.append(cleaned)
    return [t for t in tokens if t]


def suggest_mention_users(me_id: str, query: str = "", limit: int = 6) -> list[dict]:
    """Подсказки для автодополнения @упоминаний в комментарии.

    Поиск по началу имени — в Python: LIKE/lower() в SQLite не понимает
    кириллицу. Себя и заблокированных пользователей не предлагаем."""
    wanted = (query or "").strip().lower().lstrip("@")
    if not wanted:
        return []
    limit = max(1, min(int(limit or 6), 10))
    with connection() as conn:
        blocked = {
            row["blocked_id"]
            for row in conn.execute(
                "select blocked_id from user_blocks where blocker_id = ?", (me_id,)
            ).fetchall()
        }
        rows = conn.execute(
            "select id, display_name, avatar_url from users where display_name != ''"
        ).fetchall()
    prefix: list[sqlite3.Row] = []
    middle: list[sqlite3.Row] = []
    for row in rows:
        uid = row["id"]
        if uid == me_id or uid in blocked:
            continue
        name = (row["display_name"] or "").lower()
        if name.startswith(wanted):
            prefix.append(row)
        elif wanted in name:
            middle.append(row)
    out: list[dict] = []
    for row in [*prefix, *middle][:limit]:
        out.append(
            {
                "id": row["id"],
                "name": row["display_name"] or "Пользователь",
                "avatarUrl": row["avatar_url"],
            }
        )
    return out


def _resolve_mentions(
    conn: sqlite3.Connection, text: str, exclude_ids: set[str] | None = None, limit: int = MAX_MENTIONS
) -> list[dict]:
    """Пользователи, на которых указывают @токены в тексте."""
    tokens = _mention_tokens(text)
    if not tokens:
        return []
    excluded = exclude_ids or set()
    rows = conn.execute(
        "select id, display_name from users where display_name != ''"
    ).fetchall()
    by_key: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        for key in _mention_name_tokens(row["display_name"]):
            by_key.setdefault(key, []).append(row)
    out: list[dict] = []
    seen_ids: set[str] = set()
    for token in tokens:
        for row in by_key.get(token.lower(), []):
            uid = row["id"]
            if uid in excluded or uid in seen_ids:
                continue
            seen_ids.add(uid)
            out.append({"id": uid, "name": row["display_name"] or "Пользователь"})
            if len(out) >= limit:
                return out
    return out


def mention_recipients(me_id: str, text: str, exclude_ids=()) -> list[str]:
    """Id пользователей, упомянутых в комментарии (без автора и исключённых)."""
    with connection() as conn:
        found = _resolve_mentions(conn, text, {me_id, *exclude_ids})
    return [item["id"] for item in found]


def _resolve_mentions_from_users(
    users: list[sqlite3.Row], text: str, limit: int = MAX_MENTIONS
) -> list[dict]:
    """Резолв @токенов по заранее загруженному списку пользователей."""
    tokens = _mention_tokens(text)
    if not tokens:
        return []
    by_key: dict[str, list[sqlite3.Row]] = {}
    for row in users:
        for key in _mention_name_tokens(row["display_name"]):
            by_key.setdefault(key, []).append(row)
    out: list[dict] = []
    seen_ids: set[str] = set()
    for token in tokens:
        for row in by_key.get(token.lower(), []):
            uid = row["id"]
            if uid in seen_ids:
                continue
            seen_ids.add(uid)
            out.append({"id": uid, "name": row["display_name"] or "Пользователь"})
            if len(out) >= limit:
                return out
    return out


# --- комментарии ---

# Ответы — один уровень: отвечать можно только комментарию верхнего уровня,
# и все ответы лежат плоско под ним (так делает Пинтерест; ветки любой
# глубины на телефоне съедают ширину и не читаются).


def _comment_json(r: sqlite3.Row, likes: int, liked_by_me: bool, mentions: list[dict] | None = None) -> dict:
    return {
        "id": r["id"],
        "text": r["text"],
        "createdAt": int(r["created_at"] * 1000),
        "likes": likes,
        "likedByMe": liked_by_me,
        "author": {
            "id": r["user_id"],
            "name": r["display_name"] or "Пользователь",
            "avatarUrl": r["avatar_url"],
        },
        "mentions": mentions or [],
    }


def _like_stats(conn: sqlite3.Connection, comment_ids: list[str], viewer_id: str | None) -> dict:
    """Счётчики лайков одним запросом + факт «лайкнул ли зритель»."""
    if not comment_ids:
        return {}
    placeholders = ",".join("?" * len(comment_ids))
    counts = {
        row["comment_id"]: row["c"]
        for row in conn.execute(
            f"select comment_id, count(*) as c from comment_likes "
            f"where comment_id in ({placeholders}) group by comment_id",
            comment_ids,
        ).fetchall()
    }
    mine: set[str] = set()
    if viewer_id:
        mine = {
            row["comment_id"]
            for row in conn.execute(
                f"select comment_id from comment_likes where user_id = ? "
                f"and comment_id in ({placeholders})",
                [viewer_id, *comment_ids],
            ).fetchall()
        }
    return {cid: {"likes": counts.get(cid, 0), "likedByMe": cid in mine} for cid in comment_ids}


def _pin_visible(conn: sqlite3.Connection, pin_id: str, viewer_id: str | None) -> bool:
    """Пин существует и виден зрителю: публично — только опубликованный и не
    скрытый модерацией; владельцу виден и свой неопубликованный (как в
    pins.get_user_pin). Скрытый модерацией чужой пин не существует."""
    row = pins.row_by_id(conn, pin_id)
    if row is None:
        return False
    if row["status"] == "published" and not row["is_hidden"]:
        return True
    return bool(viewer_id) and row["user_id"] == viewer_id and row["status"] != "published"


def pin_visible(pin_id: str, viewer_id: str | None = None) -> bool:
    """Виден ли пин зрителю: нужно потоку комментариев до подписки, чтобы
    скрытый или неопубликованный пин не открывал события посторонним."""
    with connection() as conn:
        return _pin_visible(conn, pin_id, viewer_id)


def pin_id_of_comment(comment_id: str) -> str | None:
    """Пин комментария: поток комментариев шлём в тему этого пина."""
    with connection() as conn:
        row = conn.execute(
            "select pin_id from comments where id = ?", (comment_id,)
        ).fetchone()
        return row["pin_id"] if row is not None else None


def list_comments(pin_id: str, viewer_id: str | None = None) -> list[dict]:
    with connection() as conn:
        if not _pin_visible(conn, pin_id, viewer_id):
            return []
        rows = conn.execute(
            "select c.*, u.display_name, u.avatar_url from comments c "
            "join users u on u.id = c.user_id where c.pin_id = ? "
            "order by c.created_at asc limit ?",
            (pin_id, COMMENTS_PAGE),
        ).fetchall()
        blocked_ids: set[str] = set()
        if viewer_id:
            blocked_ids = {
                r["blocked_id"]
                for r in conn.execute(
                    "select blocked_id from user_blocks where blocker_id = ?", (viewer_id,)
                ).fetchall()
            }
        if blocked_ids:
            rows = [r for r in rows if r["user_id"] not in blocked_ids]
        stats = _like_stats(conn, [r["id"] for r in rows], viewer_id)
        mentions_map: dict[str, list[dict]] = {}
        if rows:
            users = conn.execute(
                "select id, display_name from users where display_name != ''"
            ).fetchall()
            for r in rows:
                tokens = _mention_tokens(r["text"])
                if not tokens:
                    continue
                resolved = _resolve_mentions_from_users(users, r["text"])
                if resolved:
                    mentions_map[r["id"]] = resolved
        top: list[dict] = []
        by_parent: dict[str, list[dict]] = {}
        hidden_top_ids: set[str] = set()
        for r in rows:
            if r["user_id"] in blocked_ids:
                continue
            s = stats.get(r["id"], {"likes": 0, "likedByMe": False})
            item = _comment_json(
                r, s["likes"], s["likedByMe"], mentions_map.get(r["id"])
            )
            if r["parent_id"]:
                by_parent.setdefault(r["parent_id"], []).append(item)
            else:
                item["replies"] = []
                top.append(item)
                hidden_top_ids.add(r["id"])
        # ответы комментариев, которые не попали в верхний уровень (автор
        # заблокирован или родитель скрыт), тоже не показываем
        top_ids = {item["id"] for item in top}
        by_parent = {
            pid: replies
            for pid, replies in by_parent.items()
            if pid in top_ids
        }
        for item in top:
            item["replies"] = by_parent.get(item["id"], [])
        return top


def _require_comment(conn: sqlite3.Connection, comment_id: str) -> sqlite3.Row:
    row = conn.execute("select * from comments where id = ?", (comment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "comment not found")
    return row


def parent_author_id(comment_id: str) -> str | None:
    """Автор родительского комментария — адресат уведомления об ответе."""
    with connection() as conn:
        row = conn.execute(
            "select user_id from comments where id = ?", (comment_id,)
        ).fetchone()
        return row["user_id"] if row else None


def add_comment(me_id: str, pin_id: str, raw_text: str, parent_id: str | None = None) -> str:
    text = raw_text.strip()[:MAX_COMMENT_LEN]
    if not text:
        raise HTTPException(400, "empty comment")
    # Локальная текстовая модерация комментария: мат/оскорбления, спам и
    # фишинг-ссылки. Сбой модели не ломает общение (fail-open): остаётся
    # постмодерация по жалобам.
    try:
        assessment = local_text_moderation.assess(text)
    except Exception:
        log.exception("text moderation failed for comment")
        assessment = None
    if assessment and assessment.get("verdict") == "rejected":
        raise HTTPException(
            400, local_text_moderation.rejection_message(assessment, "Комментарий")
        )
    comment_id = str(uuid.uuid4())
    with connection() as conn:
        if not _pin_visible(conn, pin_id, me_id):
            raise HTTPException(404, "pin not found")
        pin_owner = pins.owner_id_of(conn, pin_id)
        if pin_owner is not None and is_blocked_between(conn, me_id, pin_owner):
            raise HTTPException(403, "blocked")
        if parent_id:
            parent = _require_comment(conn, parent_id)
            # ответ только в тот же пин и только на комментарий верхнего уровня
            if parent["pin_id"] != pin_id or parent["parent_id"]:
                raise HTTPException(400, "invalid parent")
        conn.execute(
            "insert into comments (id, pin_id, user_id, parent_id, text, created_at) "
            "values (?, ?, ?, ?, ?, ?)",
            (comment_id, pin_id, me_id, parent_id, text, time.time()),
        )
    return comment_id


def delete_comment(me_id: str, comment_id: str) -> None:
    with connection() as conn:
        row = conn.execute("select * from comments where id = ?", (comment_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "not found")
        # автор комментария или владелец пина
        if row["user_id"] != me_id and pins.owner_id_of(conn, row["pin_id"]) != me_id:
            raise HTTPException(403, "not allowed")
        # ответы без FK на родителя — чистятся руками, как и лайки
        conn.execute(
            "delete from comment_likes where comment_id in "
            "(select id from comments where parent_id = ? or id = ?)",
            (comment_id, comment_id),
        )
        conn.execute("delete from comments where parent_id = ? or id = ?", (comment_id, comment_id))


def like_comment(me_id: str, comment_id: str) -> int:
    """Лайк комментария; возвращает новый счётчик. Комментарий должен жить
    на существующем пине — комментарии мёртвых пинов не лайкаются."""
    with connection() as conn:
        comment = _require_comment(conn, comment_id)
        if pins.owner_id_of(conn, comment["pin_id"]) is None:
            raise HTTPException(404, "comment not found")
        conn.execute(
            "insert or ignore into comment_likes (user_id, comment_id, created_at) "
            "values (?, ?, ?)",
            (me_id, comment_id, time.time()),
        )
        return conn.execute(
            "select count(*) as c from comment_likes where comment_id = ?", (comment_id,)
        ).fetchone()["c"]


def unlike_comment(me_id: str, comment_id: str) -> int:
    with connection() as conn:
        conn.execute(
            "delete from comment_likes where user_id = ? and comment_id = ?", (me_id, comment_id)
        )
        return conn.execute(
            "select count(*) as c from comment_likes where comment_id = ?", (comment_id,)
        ).fetchone()["c"]


# --- чистка (вызывается из erasure.py) ---


def remove_pin_rows(conn: sqlite3.Connection, pin_id: str) -> None:
    """Комментарии ссылаются на pin_id без FK — иначе они пережили бы пин."""
    conn.execute(
        "delete from comment_likes where comment_id in "
        "(select id from comments where pin_id = ?)",
        (pin_id,),
    )
    conn.execute("delete from comments where pin_id = ?", (pin_id,))


def remove_user_rows(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute("delete from comment_likes where user_id = ?", (user_id,))
    # ответы чужих людей на комментарии этого пользователя: parent_id без FK,
    # без этой строки они пережили бы родителя и выпадали бы из выдачи
    conn.execute(
        "delete from comment_likes where comment_id in "
        "(select id from comments where parent_id in "
        "(select id from comments where user_id = ?))",
        (user_id,),
    )
    conn.execute(
        "delete from comments where parent_id in (select id from comments where user_id = ?)",
        (user_id,),
    )
    conn.execute("delete from comments where user_id = ?", (user_id,))


def remove_replies_to_user_comments(conn: sqlite3.Connection, user_id: str) -> None:
    """Хук для erase_account: комментарии самого пользователя уходят по каскаду
    FK (user_id references users), но ответы чужих людей на них — нет."""
    conn.execute(
        "delete from comment_likes where comment_id in "
        "(select id from comments where parent_id in "
        "(select id from comments where user_id = ?))",
        (user_id,),
    )
    conn.execute(
        "delete from comments where parent_id in (select id from comments where user_id = ?)",
        (user_id,),
    )


def remove_rows_of_user_pins(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute(
        "delete from comment_likes where comment_id in "
        "(select id from comments where pin_id in (select id from pins where user_id = ?))",
        (user_id,),
    )
    conn.execute(
        "delete from comments where pin_id in (select id from pins where user_id = ?)",
        (user_id,),
    )
