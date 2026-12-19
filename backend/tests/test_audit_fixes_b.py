# Регрессии аудита 2026-12-18 (группа B): B9, B10, B12, B13, B14.
#
# Ключевые гарантии: поиск по группам видит старые совпадения; комментарии
# к несуществующим/скрытым/отклонённым пинам не создаются и не показываются;
# личным считается только чат ровно на двоих; удаление последнего сообщения
# пересчитывает last_message_at; публичный pinsCount не считает невидимые пины.

import sqlite3
import time
import uuid

from backend.db import DB_PATH

from conftest import PNG, upload


def _db(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _exec(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(sql, params)


def _other(client, register, name="Другой"):
    other = register(display_name=name)
    return {
        "cookies": {"pinly_session": other.cookies["pinly_session"]},
        "id": other.json()["user"]["id"],
    }


def test_b9_group_search_finds_old_match_with_small_limit(client, user):
    needle = f"needle-{uuid.uuid4().hex[:10]}"
    oldest = client.post(
        "/api/groups",
        json={"title": f"Старая группа {needle}"},
        cookies=user["cookies"],
    ).json()["group"]
    # пять более свежих групп без искомой подстроки — старый SQL-прелимит
    # limit*5 при limit=1 отсекал самую старую ещё до Python-фильтра
    for i in range(5):
        client.post(
            "/api/groups",
            json={"title": f"Свежая группа {i} {uuid.uuid4().hex[:6]}"},
            cookies=user["cookies"],
        )

    found = client.get(
        "/api/groups", params={"q": needle, "limit": 1}
    ).json()["groups"]
    assert [g["id"] for g in found] == [oldest["id"]]


def test_b10_comment_requires_existing_visible_pin(client, user, register):
    other = _other(client, register)

    # несуществующий пин — 404 и никаких строк
    missing = f"up-none-{uuid.uuid4().hex[:8]}"
    r = client.post(
        f"/api/pin/{missing}/comments", json={"text": "привет"}, cookies=other["cookies"]
    )
    assert r.status_code == 404
    assert _db("select * from comments where pin_id = ?", (missing,)) == []
    assert client.get(f"/api/pin/{missing}/comments").json()["comments"] == []

    # скрытый модерацией пин
    hidden = upload(user, content=PNG).json()["pin"]
    _exec("update pins set is_hidden = 1 where id = ?", (hidden["id"],))
    r = client.post(
        f"/api/pin/{hidden['id']}/comments", json={"text": "скрытый"}, cookies=other["cookies"]
    )
    assert r.status_code == 404
    assert _db("select * from comments where pin_id = ?", (hidden["id"],)) == []
    assert client.get(f"/api/pin/{hidden['id']}/comments").json()["comments"] == []

    # отклонённый пин
    rejected = upload(user, content=PNG).json()["pin"]
    _exec("update pins set status = 'rejected' where id = ?", (rejected["id"],))
    r = client.post(
        f"/api/pin/{rejected['id']}/comments",
        json={"text": "отклонённый"},
        cookies=other["cookies"],
    )
    assert r.status_code == 404
    assert _db("select * from comments where pin_id = ?", (rejected["id"],)) == []
    assert client.get(f"/api/pin/{rejected['id']}/comments").json()["comments"] == []

    # опубликованный пин комментарии принимает и показывает
    ok_pin = upload(user, content=PNG).json()["pin"]
    r = client.post(
        f"/api/pin/{ok_pin['id']}/comments", json={"text": "нормальный"}, cookies=other["cookies"]
    )
    assert r.status_code == 200
    listed = client.get(f"/api/pin/{ok_pin['id']}/comments").json()["comments"]
    assert len(listed) == 1 and listed[0]["text"] == "нормальный"


def test_b12_triple_chat_is_not_a_pair_chat(client, register):
    from backend.chats import find_pair_chat

    a, b, c = register(), register(), register()
    aid, bid, cid = (x.json()["user"]["id"] for x in (a, b, c))

    # групповой чат на троих заводим напрямую: API создаёт только личные
    triple = f"triple-{uuid.uuid4().hex[:8]}"
    now = time.time()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("insert into chats (id, created_at) values (?, ?)", (triple, now))
        conn.executemany(
            "insert into chat_members (chat_id, user_id, last_read_at) values (?, ?, 0)",
            [(triple, aid), (triple, bid), (triple, cid)],
        )
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        assert find_pair_chat(conn, aid, bid) is None

    r = client.post("/api/chats", json={"userId": bid}, cookies=a.cookies)
    assert r.status_code == 200, r.text
    chat_id = r.json()["chat"]["id"]
    assert chat_id != triple
    members = _db("select user_id from chat_members where chat_id = ?", (chat_id,))
    assert {m["user_id"] for m in members} == {aid, bid}


def test_b13_delete_message_recalculates_last_message_at(client, register, user):
    b = register()
    chat_id = client.post(
        "/api/chats", json={"userId": b.json()["user"]["id"]}, cookies=user["cookies"]
    ).json()["chat"]["id"]
    first = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "первое"},
        cookies=user["cookies"],
    ).json()["message"]
    second = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "второе"},
        cookies=user["cookies"],
    ).json()["message"]

    # удаляем последнее — время должно откатиться ко времени первого
    assert client.delete(f"/api/messages/{second['id']}", cookies=user["cookies"]).status_code == 204
    rows = _db("select last_message_at from chats where id = ?", (chat_id,))
    assert rows[0]["last_message_at"] == first["createdAt"] / 1000.0

    items = client.get("/api/chats", cookies=user["cookies"]).json()["items"]
    item = next(i for i in items if i["id"] == chat_id)
    assert item["lastMessage"]["text"] == "первое"
    assert item["updatedAt"] == first["createdAt"]

    # пустой чат — last_message_at снова NULL
    assert client.delete(f"/api/messages/{first['id']}", cookies=user["cookies"]).status_code == 204
    rows = _db("select last_message_at from chats where id = ?", (chat_id,))
    assert rows[0]["last_message_at"] is None


def test_b14_profile_pins_count_only_public_pins(client, register):
    author = register(display_name="Автор")
    uid = author.json()["user"]["id"]
    cookies = author.cookies

    # ровно один опубликованный пин — базовая единица счёта
    published = upload(
        {"client": client, "cookies": cookies, "id": uid}, content=PNG
    ).json()["pin"]
    assert client.get(f"/api/users/{uid}").json()["user"]["pinsCount"] == 1

    rejected = upload(
        {"client": client, "cookies": cookies, "id": uid}, content=PNG
    ).json()["pin"]
    _exec("update pins set status = 'rejected' where id = ?", (rejected["id"],))
    hidden = upload(
        {"client": client, "cookies": cookies, "id": uid}, content=PNG
    ).json()["pin"]
    _exec("update pins set is_hidden = 1 where id = ?", (hidden["id"],))

    profile = client.get(f"/api/users/{uid}").json()["user"]
    assert profile["pinsCount"] == 1
    # список пинов автора тоже показывает только опубликованный
    pins = client.get(f"/api/users/{uid}/pins").json()["pins"]
    assert [p["id"] for p in pins] == [published["id"]]
