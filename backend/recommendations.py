# Рекомендации авторов и досок: вкус зрителя из лайков, сохранений и своих
# пинов; сравнение векторов по видам (text/image) раздельно.
#
# Если вкуса нет (нет лайков/сохранений/пинов) или в индексе нет векторов —
# фолбэк на счётчики: авторы по подписчикам и числу пинов, доски по
# сохранениям и свежести.

import sqlite3

from . import pins
from .db import connection
from .embeddings import cosine, store as vector_store

MAX_ITEMS = 6


def _avg_vectors(pin_ids: set[str]) -> dict[str, list[float]]:
    """Нормализованное среднее векторов пинов по видам."""
    out: dict[str, list[float]] = {}
    for kind in ("text", "image"):
        acc: list[float] | None = None
        count = 0
        for item in vector_store.items:
            if item["pin"].get("id") not in pin_ids:
                continue
            if item.get("kind", "text") != kind:
                continue
            vec = item.get("vector")
            if not vec:
                continue
            if acc is None:
                acc = [0.0] * len(vec)
            if len(vec) != len(acc):
                continue
            for i, value in enumerate(vec):
                acc[i] += value
            count += 1
        if acc and count:
            norm = sum(value * value for value in acc) ** 0.5
            if norm:
                out[kind] = [value / norm for value in acc]
    return out


def _score_pins(taste: dict[str, list[float]], pin_ids: set[str]) -> float | None:
    """Максимальный косинус вкуса с пинами кандидата (по своему виду)."""
    best: float | None = None
    for item in vector_store.items:
        if item["pin"].get("id") not in pin_ids:
            continue
        kind = item.get("kind", "text")
        query = taste.get(kind)
        vec = item.get("vector")
        if not query or not vec or len(query) != len(vec):
            continue
        score = cosine(query, vec)
        if best is None or score > best:
            best = score
    return best


def _score_centroid(taste: dict[str, list[float]], pin_ids: set[str]) -> float | None:
    """Косинус вкуса с центроидом векторов пинов доски (по видам)."""
    centroids = _avg_vectors(pin_ids)
    best: float | None = None
    for kind, centroid in centroids.items():
        query = taste.get(kind)
        if not query or len(query) != len(centroid):
            continue
        score = cosine(query, centroid)
        if best is None or score > best:
            best = score
    return best


def recommendations(me_id: str) -> dict:
    with connection() as conn:
        following = {
            r["followee_id"]
            for r in conn.execute(
                "select followee_id from follows where follower_id = ?", (me_id,)
            ).fetchall()
        }
        blocked: set[str] = set()
        for r in conn.execute(
            "select blocker_id, blocked_id from user_blocks "
            "where blocker_id = ? or blocked_id = ?",
            (me_id, me_id),
        ).fetchall():
            other = r["blocked_id"] if r["blocker_id"] == me_id else r["blocker_id"]
            if other != me_id:
                blocked.add(other)
        excluded_users = following | blocked | {me_id}

        taste_ids: set[str] = {
            r["pin_id"]
            for r in conn.execute(
                "select pin_id from likes where user_id = ?", (me_id,)
            ).fetchall()
        }
        taste_ids.update(
            r["pin_id"]
            for r in conn.execute(
                "select bp.pin_id from board_pins bp join boards b on b.id = bp.board_id "
                "where b.user_id = ?",
                (me_id,),
            ).fetchall()
        )
        taste_ids.update(
            r["id"]
            for r in conn.execute(
                f"select id from pins where user_id = ? and {pins.visible_clause()}",
                (me_id,),
            ).fetchall()
        )

        user_rows = conn.execute(
            "select u.id, u.display_name, u.avatar_url, "
            f"(select count(*) from pins p where p.user_id = u.id and {pins.visible_clause('p')}) "
            "as pins_count, "
            "(select count(*) from follows f where f.followee_id = u.id) as followers "
            "from users u"
        ).fetchall()
        authors_candidates = []
        for row in user_rows:
            uid = row["id"]
            if uid in excluded_users:
                continue
            # Автор без опубликованных пинов не рекомендация: в фолбэке такие
            # аккаунты (с подписчиками, но пустым профилем) занимали верх списка.
            if row["pins_count"] <= 0:
                continue
            authors_candidates.append(
                {
                    "id": uid,
                    "name": row["display_name"] or "Пользователь",
                    "avatarUrl": row["avatar_url"],
                    "pinsCount": row["pins_count"],
                    "followers": row["followers"],
                    "isFollowing": uid in following,
                }
            )

        author_pin_ids: dict[str, set[str]] = {}
        for row in conn.execute(
            f"select id, user_id from pins where {pins.visible_clause()}"
        ).fetchall():
            author_pin_ids.setdefault(row["user_id"], set()).add(row["id"])

        board_rows = conn.execute(
            "select b.id, b.title, b.user_id, b.created_at, "
            "(select count(*) from board_pins bp where bp.board_id = b.id) as pins_count, "
            "(select count(*) from board_pins bp where bp.board_id = b.id) as saves "
            "from boards b where (b.is_secret = 0 or b.is_secret is null)"
        ).fetchall()
        boards_candidates = []
        board_pin_ids: dict[str, set[str]] = {}
        for row in board_rows:
            if row["user_id"] in excluded_users:
                continue
            if row["pins_count"] <= 0:
                continue
            boards_candidates.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "pinsCount": row["pins_count"],
                    "saves": row["saves"],
                    "createdAt": row["created_at"],
                }
            )
        for row in conn.execute(
            "select bp.board_id, bp.pin_id from board_pins bp "
            "join boards b on b.id = bp.board_id "
            "where (b.is_secret = 0 or b.is_secret is null)"
        ).fetchall():
            board_pin_ids.setdefault(row["board_id"], set()).add(row["pin_id"])

        owners: dict[str, dict] = {}
        for row in user_rows:
            owners[row["id"]] = {
                "id": row["id"],
                "name": row["display_name"] or "Пользователь",
            }

    taste = _avg_vectors(taste_ids)

    author_scored: list[tuple[float | None, dict]] = []
    for item in authors_candidates:
        score = (
            _score_pins(taste, author_pin_ids.get(item["id"], set()))
            if taste
            else None
        )
        author_scored.append((score, item))
    if taste and any(score is not None for score, _ in author_scored):
        author_scored.sort(
            key=lambda pair: (
                pair[0] is not None,
                pair[0] if pair[0] is not None else 0.0,
                pair[1]["followers"],
                pair[1]["pinsCount"],
            ),
            reverse=True,
        )
    else:
        author_scored.sort(
            key=lambda pair: (pair[1]["followers"], pair[1]["pinsCount"]),
            reverse=True,
        )
    authors = [item for _, item in author_scored[:MAX_ITEMS]]

    board_scored: list[tuple[float | None, dict]] = []
    for item in boards_candidates:
        score = (
            _score_centroid(taste, board_pin_ids.get(item["id"], set()))
            if taste
            else None
        )
        board_scored.append((score, item))
    if taste and any(score is not None for score, _ in board_scored):
        board_scored.sort(
            key=lambda pair: (
                pair[0] is not None,
                pair[0] if pair[0] is not None else 0.0,
                pair[1]["saves"],
                pair[1]["createdAt"],
            ),
            reverse=True,
        )
    else:
        board_scored.sort(
            key=lambda pair: (pair[1]["saves"], pair[1]["createdAt"]),
            reverse=True,
        )
    boards_out = []
    for _, item in board_scored[:MAX_ITEMS]:
        owner = None
        for board_row in board_rows:
            if board_row["id"] == item["id"]:
                owner = owners.get(board_row["user_id"])
                break
        boards_out.append(
            {
                "id": item["id"],
                "title": item["title"],
                "pinsCount": item["pinsCount"],
                "owner": owner,
            }
        )

    return {"authors": authors, "boards": boards_out}
