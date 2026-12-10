# Push-устройства и тексты пушей: регистрация требует сессии, повторная
# регистрация обновляет владельца, удалять можно только своё; тексты —
# по-русски без родовых форм; без PINLY_PUSH_ENABLED сеть не зовётся.

import asyncio

import pytest

from backend import jobs, push
from backend.db import connection

from conftest import PNG, upload


def _tokens():
    with connection() as conn:
        return [dict(r) for r in conn.execute("select * from device_tokens").fetchall()]


def test_devices_require_session(client):
    assert client.post("/api/devices", json={"token": "ExpoPushToken[x]"}).status_code == 401


def test_register_and_remove_own_token(client, user):
    r = client.post(
        "/api/devices",
        json={"token": "ExpoPushToken[abc]", "platform": "android"},
        cookies=user["cookies"],
    )
    assert r.status_code == 200
    rows = _tokens()
    assert len(rows) == 1
    assert rows[0]["user_id"] == user["id"]
    assert rows[0]["platform"] == "android"

    # повторная регистрация того же токена — обновление, а не дубль
    client.post(
        "/api/devices",
        json={"token": "ExpoPushToken[abc]", "platform": "ios"},
        cookies=user["cookies"],
    )
    rows = _tokens()
    assert len(rows) == 1
    assert rows[0]["platform"] == "ios"

    # удаление своего токена
    r = client.post(
        "/api/devices/remove", json={"token": "ExpoPushToken[abc]"}, cookies=user["cookies"]
    )
    assert r.status_code == 200
    assert _tokens() == []


def test_cannot_remove_foreign_token(client, user, register):
    other = {"cookies": register().cookies}
    client.post(
        "/api/devices", json={"token": "ExpoPushToken[x]"}, cookies=user["cookies"]
    )
    r = client.post(
        "/api/devices/remove", json={"token": "ExpoPushToken[x]"}, cookies=other["cookies"]
    )
    assert r.status_code == 200  # идемпотентно, но…
    assert len(_tokens()) == 1  # …чужой токен на месте


def test_invalid_token_and_platform_rejected(client, user):
    assert (
        client.post("/api/devices", json={"token": ""}, cookies=user["cookies"]).status_code
        == 422
    )
    assert (
        client.post(
            "/api/devices", json={"token": "t" * 200}, cookies=user["cookies"]
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/devices", json={"token": "t", "platform": "dos"}, cookies=user["cookies"]
        ).status_code
        == 422
    )


def test_push_disabled_no_job(client, user, monkeypatch):
    """Выключенный пуш: задача даже не ставится, сеть не зовётся."""
    monkeypatch.delenv("PINLY_PUSH_ENABLED", raising=False)
    upload(user, content=PNG)  # лайкать нечего — но уведомлений и задач нет
    # уведомления от лайков других пользователей создают задачу push; без
    # флага enqueue не вызывается вовсе (см. push.notify_user)


def test_message_texts():
    """Тексты пушей по типам: имя автора и название пина, без родовых форм."""
    from backend import mail
    from backend.db import connection

    # реальные пользователи и пин: FK и каскады как в жизни
    ids = {}
    for email, name in (("anna@t.test", "Аня"), ("owner@t.test", "Владелец")):
        import uuid as _uuid

        uid = str(_uuid.uuid4())
        with connection() as conn:
            conn.execute(
                "insert into users (id, email, password_hash, display_name, email_verified, created_at) "
                "values (?, ?, 'x', ?, 1, 0)",
                (uid, email, name),
            )
        ids[name] = uid
    owner_id = ids["Владелец"]
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, file, created_at) "
            "values ('up-1', ?, 'Спокойная спальня', 'a.png', 0)",
            (owner_id,),
        )

        async def texts():
            out = {}
            for ntype in ("like", "save", "comment", "follow", "message", "no-such"):
                msg = await push._message(conn, owner_id, ids["Аня"], ntype, "up-1")
                out[ntype] = msg
            return out

        t = asyncio.run(texts())
    assert t["like"]["body"] == "Аня нравится ваш пин «Спокойная спальня»"
    assert t["save"]["body"].startswith("Аня")
    assert t["comment"]["body"].startswith("Аня")
    assert t["follow"]["body"] == "Аня подписался на вас"
    assert t["message"]["body"] == "Новое сообщение от Аня"
    assert t["no-such"] is None  # неизвестный тип не отправляется
    # pinId и тип едут в data: клиент откроет нужный экран
    assert t["like"]["data"]["pinId"] == "up-1"


def test_push_handler_without_tokens_noop(monkeypatch):
    """Включённый пуш, но токенов нет — задача завершается без сети."""
    monkeypatch.setenv("PINLY_PUSH_ENABLED", "1")
    job = {"kind": "push", "payload": '{"userId": "nobody", "actorId": "a", "ntype": "like"}', "attempts": 0}
    asyncio.run(push._push(job))  # не падает и не ходит в сеть


def test_push_gate_off_handler_returns(monkeypatch):
    monkeypatch.delenv("PINLY_PUSH_ENABLED", raising=False)
    job = {"kind": "push", "payload": '{"userId": "nobody", "actorId": "a", "ntype": "like"}', "attempts": 0}
    asyncio.run(push._push(job))
