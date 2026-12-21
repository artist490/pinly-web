# -*- coding: utf-8 -*-
"""Единый социальный слой Pinly: реакции want, упоминания, сохранения,
пост-подборки, рекомендации, бейджи, блокировки, соавторы и челлендж."""

import json
import time
import uuid

from backend.db import connection
from backend.embeddings import store as vector_store
from backend.notification_text import message_text

from conftest import PNG, upload


def _other(client, register, name="Другой"):
    account = register(display_name=name)
    return {
        "client": client,
        "cookies": {"pinly_session": account.cookies["pinly_session"]},
        "id": account.json()["user"]["id"],
    }


def _clean_store():
    vector_store.items = []
    vector_store.means = {}


def test_want_reaction_counts_and_notifies(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    other = _other(client, register, "Гость")
    assert (
        client.put(
            f"/api/pin/{pin['id']}/reactions/want", cookies=other["cookies"]
        ).status_code
        == 204
    )
    body = client.get(
        f"/api/pin/{pin['id']}/reactions", cookies=other["cookies"]
    ).json()
    assert body["counts"]["want"] == 1
    assert "want" in body["mine"]

    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    assert any(i["type"] == "want" and i["actor"]["id"] == other["id"] for i in items)
    with connection() as conn:
        text = message_text(conn, other["id"], "want", pin["id"])
    assert text and "хочет повторить ваш пин" in text


def test_comment_mentions_notify_and_serialize(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    anna = _other(client, register, "Анна Мария")
    boris = _other(client, register, "Борис")
    commenter = _other(client, register, "Комментатор")

    res = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "@Анна привет и @Борис"},
        cookies=commenter["cookies"],
    )
    assert res.status_code == 200

    listed = client.get(f"/api/pin/{pin['id']}/comments").json()["comments"]
    comment = next(c for c in listed if c["id"] == res.json()["id"])
    mention_ids = {m["id"] for m in comment["mentions"]}
    assert anna["id"] in mention_ids and boris["id"] in mention_ids
    assert {"id": anna["id"], "name": "Анна Мария"} in comment["mentions"]

    anna_items = client.get("/api/notifications", cookies=anna["cookies"]).json()["items"]
    mentions = [i for i in anna_items if i["type"] == "mention"]
    assert mentions and mentions[0]["actor"]["id"] == commenter["id"]
    assert mentions[0]["pin"]["id"] == pin["id"]
    boris_items = client.get("/api/notifications", cookies=boris["cookies"]).json()["items"]
    assert any(i["type"] == "mention" for i in boris_items)


def test_users_suggest_for_mention(client, user, register):
    anna = _other(client, register, "Анна Мария")
    _other(client, register, "Борис")
    me = _other(client, register, "Комментатор")
    res = client.get("/api/users/suggest", params={"q": "анна"}, cookies=me["cookies"])
    assert res.status_code == 200
    users = res.json()["users"]
    assert any(u["id"] == anna["id"] and u["name"] == "Анна Мария" for u in users)
    assert all(u["id"] != me["id"] for u in users)
    assert client.get("/api/users/suggest", params={"q": "анна"}).status_code == 401


def test_comment_mention_hyphen_first_name_resolves(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    anna = _other(client, register, "Анна-Мария Иванова")
    commenter = _other(client, register, "Комментатор")
    res = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "@АннаМария привет"},
        cookies=commenter["cookies"],
    )
    assert res.status_code == 200
    listed = client.get(f"/api/pin/{pin['id']}/comments").json()["comments"]
    comment = next(c for c in listed if c["id"] == res.json()["id"])
    assert any(m["id"] == anna["id"] for m in comment["mentions"])


def test_savers_counts_only_public_boards(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    saver = _other(client, register, "Сохранивший")
    secret_saver = _other(client, register, "Скрытый")

    public_board = client.post(
        "/api/boards", json={"title": "Публичная"}, cookies=saver["cookies"]
    ).json()["board"]["id"]
    secret_board = client.post(
        "/api/boards",
        json={"title": "Тайная", "is_secret": True},
        cookies=secret_saver["cookies"],
    ).json()["board"]["id"]
    assert (
        client.put(
            f"/api/boards/{public_board}/pins/{pin['id']}",
            json=pin,
            cookies=saver["cookies"],
        ).status_code
        == 204
    )
    assert (
        client.put(
            f"/api/boards/{secret_board}/pins/{pin['id']}",
            json=pin,
            cookies=secret_saver["cookies"],
        ).status_code
        == 204
    )

    data = client.get(f"/api/pin/{pin['id']}/savers").json()
    assert data["count"] == 1
    assert [u["id"] for u in data["users"]] == [saver["id"]]
    assert data["users"][0]["avatarUrl"] is None
    assert client.get("/api/pin/no-such-pin/savers").json() == {
        "count": 0,
        "users": [],
    }
    assert len(client.get(f"/api/pin/{pin['id']}/savers?limit=1").json()["users"]) == 1


def test_board_post_publish_unpost_and_feed(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    board = client.post(
        "/api/boards", json={"title": "Подборка"}, cookies=user["cookies"]
    ).json()["board"]["id"]
    follower = _other(client, register, "Подписчик")
    client.post(f"/api/users/{user['id']}/follow", cookies=follower["cookies"])

    # пустая доска — 400
    assert (
        client.post(
            f"/api/boards/{board}/post", json={"text": "Пост"}, cookies=user["cookies"]
        ).status_code
        == 400
    )
    client.put(
        f"/api/boards/{board}/pins/{pin['id']}", json=pin, cookies=user["cookies"]
    )
    # чужой — 404
    assert (
        client.post(
            f"/api/boards/{board}/post",
            json={"text": "Пост"},
            cookies=follower["cookies"],
        ).status_code
        == 404
    )
    # секретная — 400
    secret = client.post(
        "/api/boards",
        json={"title": "Тайная", "is_secret": True},
        cookies=user["cookies"],
    ).json()["board"]["id"]
    client.put(
        f"/api/boards/{secret}/pins/{pin['id']}", json=pin, cookies=user["cookies"]
    )
    assert (
        client.post(
            f"/api/boards/{secret}/post", json={"text": "Пост"}, cookies=user["cookies"]
        ).status_code
        == 400
    )

    res = client.post(
        f"/api/boards/{board}/post",
        json={"text": "Подборка недели"},
        cookies=user["cookies"],
    )
    assert res.status_code == 200
    posted = res.json()["board"]
    assert posted["postText"] == "Подборка недели"
    assert isinstance(posted["postedAt"], int)
    assert posted["collaborators"] == []

    notif = client.get("/api/notifications", cookies=follower["cookies"]).json()["items"]
    board_posts = [i for i in notif if i["type"] == "board_post"]
    assert board_posts
    assert board_posts[0]["board"] == {"id": board, "title": "Подборка"}

    feed = client.get("/api/feed/subscriptions", cookies=follower["cookies"]).json()
    assert any(p["id"] == board for p in feed["posts"])
    post_card = next(p for p in feed["posts"] if p["id"] == board)
    assert post_card["owner"]["id"] == user["id"]
    kinds = [a["kind"] for a in feed["activity"]]
    assert "board_post" in kinds and "save" in kinds
    event = next(a for a in feed["activity"] if a["kind"] == "board_post")
    assert event["boardId"] == board and event["boardTitle"] == "Подборка"
    assert event["actor"]["id"] == user["id"]
    save_event = next(
        a
        for a in feed["activity"]
        if a["kind"] == "save" and a["pinId"] == pin["id"]
    )
    assert save_event["pinTitle"] == pin["title"]

    assert (
        client.delete(f"/api/boards/{board}/post", cookies=user["cookies"]).status_code
        == 204
    )
    after = client.get(f"/api/boards/{board}/public").json()["board"]
    assert after["postedAt"] is None and after["postText"] == ""
    feed2 = client.get("/api/feed/subscriptions", cookies=follower["cookies"]).json()
    assert not any(p["id"] == board for p in feed2["posts"])


def test_recommendations_shape_exclusions_and_fallback(client, user, register):
    _clean_store()
    upload(user, content=PNG)
    _clean_store()
    author = _other(client, register, "Автор Два")
    pin = upload(author, content=PNG).json()["pin"]
    _clean_store()
    board = client.post(
        "/api/boards", json={"title": "Доска автора"}, cookies=author["cookies"]
    ).json()["board"]["id"]
    client.put(
        f"/api/boards/{board}/pins/{pin['id']}", json=pin, cookies=author["cookies"]
    )
    empty_board = client.post(
        "/api/boards", json={"title": "Пустая"}, cookies=author["cookies"]
    ).json()["board"]["id"]
    secret_board = client.post(
        "/api/boards",
        json={"title": "Тайная", "is_secret": True},
        cookies=author["cookies"],
    ).json()["board"]["id"]
    client.put(
        f"/api/boards/{secret_board}/pins/{pin['id']}", json=pin, cookies=author["cookies"]
    )

    res = client.get("/api/me/recommendations", cookies=user["cookies"])
    assert res.status_code == 200
    data = res.json()
    assert set(data) == {"authors", "boards"}
    authors = data["authors"]
    assert any(a["id"] == author["id"] for a in authors)
    assert all(a["id"] != user["id"] for a in authors)
    assert set(authors[0]) == {
        "id",
        "name",
        "avatarUrl",
        "pinsCount",
        "followers",
        "isFollowing",
    }
    board_ids = {b["id"] for b in data["boards"]}
    assert board in board_ids
    assert empty_board not in board_ids and secret_board not in board_ids
    assert all(b["owner"]["id"] != user["id"] for b in data["boards"])
    assert set(data["boards"][0]) == {"id", "title", "pinsCount", "owner"}

    # подписка исключает автора и его доски
    client.post(f"/api/users/{author['id']}/follow", cookies=user["cookies"])
    data2 = client.get("/api/me/recommendations", cookies=user["cookies"]).json()
    assert all(a["id"] != author["id"] for a in data2["authors"])
    assert all(b["owner"]["id"] != author["id"] for b in data2["boards"])
    assert client.get("/api/me/recommendations").status_code == 401


def test_recommendations_rank_by_taste_vectors(client, user, register):
    _clean_store()
    try:
        near_author = _other(client, register, "Близкий автор")
        far_author = _other(client, register, "Далёкий автор")
        near_pin = upload(near_author, content=PNG, title="Близкий пин").json()["pin"]["id"]
        far_pin = upload(far_author, content=PNG, title="Далёкий пин").json()["pin"]["id"]
        _clean_store()
        client.put("/api/likes/taste-pin", cookies=user["cookies"])
        vector_store.means = {"text": [0.0, 0.0], "image": [0.0, 0.0]}
        vector_store.items = [
            {"pin": {"id": "taste-pin"}, "vector": [1.0, 0.0], "kind": "text"},
            {"pin": {"id": near_pin}, "vector": [1.0, 0.05], "kind": "text"},
            {"pin": {"id": far_pin}, "vector": [0.0, 1.0], "kind": "text"},
        ]
        data = client.get("/api/me/recommendations", cookies=user["cookies"]).json()
        authors = [a["id"] for a in data["authors"]]
        assert near_author["id"] in authors and far_author["id"] in authors
        assert authors.index(near_author["id"]) < authors.index(far_author["id"])
    finally:
        _clean_store()


def test_badges_and_is_blocked_by_me(client, user, register):
    target = _other(client, register, "Мастер")
    uid = target["id"]
    now = time.time()
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, file, status, published_at, created_at) "
            "values (?, ?, ?, ?, ?, ?, ?)",
            (f"up-{uuid.uuid4().hex}", uid, "П", "a.png", "published", now, now),
        )
    prof = client.get(f"/api/users/{uid}").json()["user"]
    assert {"id": "author", "label": "Автор"} in prof["badges"]
    assert prof["isBlockedByMe"] is False

    with connection() as conn:
        for _ in range(9):
            conn.execute(
                "insert into pins (id, user_id, title, file, status, published_at, created_at) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (f"up-{uuid.uuid4().hex}", uid, "П", "a.png", "published", now, now),
            )
        for i in range(10):
            fid = str(uuid.uuid4())
            conn.execute(
                "insert into users (id, email, password_hash, display_name, email_verified, created_at) "
                "values (?, ?, 'x', 'Ф', 1, ?)",
                (fid, f"badge{i}-{fid[:8]}@example.test", now),
            )
            conn.execute(
                "insert into follows (follower_id, followee_id, created_at) values (?, ?, ?)",
                (fid, uid, now),
            )
        for _ in range(10):
            conn.execute(
                "insert into comments (id, pin_id, user_id, text, created_at) "
                "values (?, ?, ?, 'к', ?)",
                (str(uuid.uuid4()), "up-any", uid, now),
            )
    prof2 = client.get(f"/api/users/{uid}").json()["user"]
    badge_ids = {b["id"] for b in prof2["badges"]}
    assert {"author", "master", "popular", "conversationalist"} <= badge_ids
    assert prof2["pinsCount"] == 10 and prof2["followers"] >= 10

    blocker = _other(client, register, "Блокировщик")
    assert (
        client.put(f"/api/users/{uid}/block", cookies=blocker["cookies"]).json()
        == {"ok": True}
    )
    as_blocker = client.get(
        f"/api/users/{uid}", cookies=blocker["cookies"]
    ).json()["user"]
    assert as_blocker["isBlockedByMe"] is True
    as_self = client.get(
        f"/api/users/{blocker['id']}", cookies=blocker["cookies"]
    ).json()["user"]
    assert as_self["isBlockedByMe"] is False and as_self["isSelf"] is True


def test_blocking_rules_and_hidden_comments(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    other = _other(client, register, "Другой")
    cid = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "до блока"},
        cookies=other["cookies"],
    ).json()["id"]
    assert (
        client.post(
            f"/api/users/{user['id']}/follow", cookies=other["cookies"]
        ).status_code
        == 200
    )

    assert (
        client.put(f"/api/users/{user['id']}/block", cookies=user["cookies"]).status_code
        == 400
    )
    assert (
        client.put(
            "/api/users/no-such-user/block", cookies=user["cookies"]
        ).status_code
        == 404
    )

    assert (
        client.put(
            f"/api/users/{other['id']}/block", cookies=user["cookies"]
        ).json()
        == {"ok": True}
    )
    prof = client.get(f"/api/users/{user['id']}").json()["user"]
    assert prof["followers"] == 0

    assert (
        client.post(
            f"/api/users/{user['id']}/follow", cookies=other["cookies"]
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/users/{other['id']}/follow", cookies=user["cookies"]
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/pin/{pin['id']}/comments",
            json={"text": "после блока"},
            cookies=other["cookies"],
        ).status_code
        == 403
    )

    as_blocker = client.get(
        f"/api/pin/{pin['id']}/comments", cookies=user["cookies"]
    ).json()["comments"]
    assert all(c["author"]["id"] != other["id"] for c in as_blocker)
    anon = client.get(f"/api/pin/{pin['id']}/comments").json()["comments"]
    assert any(c["id"] == cid for c in anon)

    # чужую блокировку снять нельзя: у other своей блокировки на user нет
    assert (
        client.delete(
            f"/api/users/{user['id']}/block", cookies=other["cookies"]
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/pin/{pin['id']}/comments",
            json={"text": "всё ещё блок"},
            cookies=other["cookies"],
        ).status_code
        == 403
    )

    assert (
        client.delete(
            f"/api/users/{other['id']}/block", cookies=user["cookies"]
        ).json()
        == {"ok": True}
    )
    assert (
        client.post(
            f"/api/pin/{pin['id']}/comments",
            json={"text": "снова можно"},
            cookies=other["cookies"],
        ).status_code
        == 200
    )


def test_board_collaborators_flow(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    board = client.post(
        "/api/boards", json={"title": "Совместная"}, cookies=user["cookies"]
    ).json()["board"]["id"]
    collab = _other(client, register, "Соавтор")
    outsider = _other(client, register, "Посторонний")

    res = client.post(
        f"/api/boards/{board}/collaborators",
        json={"user_id": collab["id"]},
        cookies=user["cookies"],
    )
    assert res.status_code == 200
    assert [c["id"] for c in res.json()["collaborators"]] == [collab["id"]]

    items = client.get("/api/notifications", cookies=collab["cookies"]).json()["items"]
    invites = [i for i in items if i["type"] == "board_invite"]
    assert invites and invites[0]["board"]["id"] == board

    collab_boards = client.get("/api/boards", cookies=collab["cookies"]).json()["boards"]
    card = next(b for b in collab_boards if b["id"] == board)
    assert card["role"] == "collab"
    own_boards = client.get("/api/boards", cookies=user["cookies"]).json()["boards"]
    assert next(b for b in own_boards if b["id"] == board)["role"] == "owner"

    assert (
        client.put(
            f"/api/boards/{board}/pins/{pin['id']}",
            json=pin,
            cookies=collab["cookies"],
        ).status_code
        == 204
    )
    assert client.get(f"/api/boards/{board}/public").json()["board"]["pinsCount"] == 1

    other_pin = {"id": "other-pin", "title": "X", "width": 8, "height": 8}
    assert (
        client.put(
            f"/api/boards/{board}/pins/other-pin",
            json=other_pin,
            cookies=outsider["cookies"],
        ).status_code
        == 404
    )
    # переименование и удаление — только владелец
    assert (
        client.patch(
            f"/api/boards/{board}", json={"title": "Нельзя"}, cookies=collab["cookies"]
        ).status_code
        == 404
    )

    assert (
        client.post(
            f"/api/boards/{board}/collaborators",
            json={"user_id": user["id"]},
            cookies=user["cookies"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/boards/{board}/collaborators",
            json={"user_id": "no-such"},
            cookies=user["cookies"],
        ).status_code
        == 404
    )
    secret = client.post(
        "/api/boards",
        json={"title": "Тайная", "is_secret": True},
        cookies=user["cookies"],
    ).json()["board"]["id"]
    assert (
        client.post(
            f"/api/boards/{secret}/collaborators",
            json={"user_id": collab["id"]},
            cookies=user["cookies"],
        ).status_code
        == 400
    )

    assert (
        client.delete(
            f"/api/boards/{board}/collaborators/{collab['id']}",
            cookies=user["cookies"],
        ).status_code
        == 204
    )
    assert all(
        b["id"] != board
        for b in client.get("/api/boards", cookies=collab["cookies"]).json()["boards"]
    )
    assert (
        client.put(
            f"/api/boards/{board}/pins/{pin['id']}",
            json=pin,
            cookies=collab["cookies"],
        ).status_code
        == 404
    )


def test_challenge_current_structure_and_pins(client, user):
    res = client.get("/api/challenges/current")
    assert res.status_code == 200
    ch = res.json()["challenge"]
    assert set(ch) == {
        "tag",
        "title",
        "description",
        "startsAt",
        "endsAt",
        "participants",
        "pins",
    }
    assert ch["tag"] in {
        "еда", "десерт", "выпечка", "фрукты", "ягоды", "декор",
        "интерьер", "природа", "путешествия", "мода", "искусство",
    }
    assert ch["endsAt"] - ch["startsAt"] == 7 * 24 * 3600 * 1000
    from datetime import datetime, timezone

    start = datetime.fromtimestamp(ch["startsAt"] / 1000, tz=timezone.utc)
    assert start.weekday() == 0 and start.hour == 0 and start.minute == 0

    now = time.time()
    p1 = f"up-{uuid.uuid4().hex}"
    p2 = f"up-{uuid.uuid4().hex}"
    p3 = f"up-{uuid.uuid4().hex}"
    with connection() as conn:
        for pid, tag in ((p1, ch["tag"]), (p2, ch["tag"]), (p3, "другойтег")):
            conn.execute(
                "insert into pins (id, user_id, title, file, tags, status, published_at, created_at) "
                "values (?, ?, ?, 'a.png', ?, 'published', ?, ?)",
                (pid, user["id"], f"Пин {pid}", json.dumps([tag], ensure_ascii=False), now, now),
            )
    data = client.get("/api/challenges/current").json()["challenge"]
    ids = {p["id"] for p in data["pins"]}
    assert p1 in ids and p2 in ids and p3 not in ids
    assert data["participants"] == len({p["userId"] for p in data["pins"]})
    assert data["participants"] >= 1


def test_account_erasure_with_blocks_and_collaborators(client, user, register):
    board = client.post(
        "/api/boards", json={"title": "Общая"}, cookies=user["cookies"]
    ).json()["board"]["id"]
    leaver = _other(client, register, "Уходящий")
    client.post(
        f"/api/boards/{board}/collaborators",
        json={"user_id": leaver["id"]},
        cookies=user["cookies"],
    )
    client.put(f"/api/users/{user['id']}/block", cookies=leaver["cookies"])
    res = client.request(
        "DELETE",
        "/api/auth/account",
        json={"password": "secret12345"},
        cookies=leaver["cookies"],
    )
    assert res.status_code == 200
    with connection() as conn:
        assert (
            conn.execute(
                "select count(*) from user_blocks where blocker_id = ? or blocked_id = ?",
                (leaver["id"], leaver["id"]),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "select count(*) from board_collaborators where user_id = ?",
                (leaver["id"],),
            ).fetchone()[0]
            == 0
        )
