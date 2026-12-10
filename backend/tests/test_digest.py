# Дайджест: подписки → подборка за окно, отписка через notification_prefs,
# доступ по секрету для планировщика; без brevo-транспорта — skipped.

import pytest

from backend import digest, mail
from backend.db import connection

from conftest import PNG, upload


def test_collect_groups_by_subscriber(client, user, register):
    """Пин подписки попадает в подборку, чужой — нет."""
    pin = upload(user, content=PNG, title="Дачный закат").json()["pin"]
    follower = {"id": register().json()["user"]["id"]}
    with connection() as conn:
        # подписка: follower → user
        conn.execute(
            "insert into follows (follower_id, followee_id, created_at) values (?, ?, 0)",
            (follower["id"], user["id"]),
        )

    got = digest.collect(days=7)
    mine = [g for g in got if g["email"].endswith("@example.test") and g["pins"]]
    assert mine, "хоть один подписчик с пинами"
    assert all(
        p["title"] == "Дачный закат" for g in mine for p in g["pins"] if g["userId"] == follower["id"]
    )


def test_unsubscribed_not_collected(client, user, register):
    """Выключенный тип digest убирает пользователя из рассылки."""
    # у user есть подписчики? не важно: сам user подписан на кого-то?
    # проверяем прямой запрет: выключенный digest исключает из collect
    me = client.get("/api/auth/me", cookies=user["cookies"]).json()["user"]
    # подписка на кого-нибудь обязательна (_subscribers берёт только с подписками)
    other_id = register().json()["user"]["id"]
    with connection() as conn:
        conn.execute(
            "insert into follows (follower_id, followee_id, created_at) values (?, ?, 0)",
            (me["id"], other_id),
        )
    email = me["id"]  # сверяем по id: collect возвращает userId
    client.put("/api/notifications/prefs", json={"digest": False}, cookies=user["cookies"])
    ids = {g["userId"] for g in digest.collect(days=7)}
    assert email not in ids


def test_digest_endpoint_requires_secret_or_owner(client, user, register):
    r = client.post("/api/admin/digest")
    assert r.status_code in (401, 403, 404)
    # с секретом — доступ есть (транспорт dev → skipped, без сети)
    import os

    os.environ["PINLY_DIGEST_TOKEN"] = "secret-token"
    try:
        r = client.post("/api/admin/digest", headers={"Authorization": "Bearer secret-token"})
        assert r.status_code == 200
        assert r.json()["sent"] == 0
    finally:
        os.environ.pop("PINLY_DIGEST_TOKEN", None)


def test_send_digest_without_brevo_is_skipped(monkeypatch):
    monkeypatch.delenv("PINLY_BREVO_API_KEY", raising=False)
    summary = digest.send_digest(days=7)
    assert summary["sent"] == 0
    assert "transport=" in summary.get("reason", "")
