# Полноценная админка (backend/admin.py + routers/admin.py): обзор,
# пользователи, пины, группы, комментарии, задачи, система и журнал.
#
# Ключевые гарантии: без владельца — 403/404 на всех маршрутах панели;
# действия над собой (бан/удаление) запрещены; необратимое удаление идёт
# через erasure и пишется в admin_audit; скрытие обратимо и гасит жалобы.

import sqlite3
import time

import os
import uuid

import pytest

from backend.db import DB_PATH, connection

from conftest import PNG, upload


def db(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _cookies(response):
    return {"pinly_session": response.cookies["pinly_session"]}


def _other(client, register, name="Другой"):
    other = register(display_name=name)
    return {"cookies": _cookies(other), "id": other.json()["user"]["id"]}


@pytest.fixture
def owner_env(monkeypatch):
    # Уникальный адрес на тест: фиксированный "owner@example.test" сталкивался
    # сам с собой, когда два теста с ним попадали в один xdist-воркер
    # (общая БД) - второй получал email_taken.
    monkeypatch.setenv("PINLY_OWNER_EMAIL", f"owner-{uuid.uuid4().hex[:8]}@example.test")
    monkeypatch.delenv("PINLY_ENV", raising=False)


def test_admin_requires_owner(client, register, owner_env):
    owner = register(email=os.environ["PINLY_OWNER_EMAIL"])
    stranger = register(display_name="Чужой")

    for path in (
        "/api/admin/overview",
        "/api/admin/users",
        "/api/admin/pins",
        "/api/admin/groups",
        "/api/admin/comments",
        "/api/admin/jobs",
        "/api/admin/system",
        "/api/admin/audit",
    ):
        assert client.get(path, cookies=stranger.cookies).status_code == 403, path
        assert client.get(path, cookies=owner.cookies).status_code == 200, path
    # аноним — 401, а не 403: сессии нет вовсе
    assert client.get("/api/admin/overview").status_code == 401


def test_admin_locked_in_production_without_owner(client, register, monkeypatch):
    someone = register()
    monkeypatch.setenv("PINLY_ENV", "production")
    monkeypatch.delenv("PINLY_OWNER_EMAIL", raising=False)
    assert client.get("/api/admin/overview", cookies=someone.cookies).status_code == 404


def test_overview_shape(client, user):
    pin = upload(user, content=PNG).json()["pin"]
    data = client.get("/api/admin/overview", cookies=user["cookies"]).json()
    assert set(data) == {
        "users", "pins", "boards", "groups", "comments", "reportsOpen",
        "appealsOpen", "likes", "chats", "messages", "jobs", "events7d",
        "visitors7d", "daily", "topPins", "topAuthors", "recentUsers",
    }
    assert data["users"]["total"] >= 1
    assert data["pins"]["total"] >= 1
    assert any(p["id"] == pin["id"] for p in data["topPins"])
    assert any(u["id"] == user["id"] for u in data["recentUsers"])


def test_users_list_search_filter_and_detail(client, user, register):
    victim = _other(client, register, name="Нарушитель")
    upload({"client": client, "cookies": victim["cookies"]}, content=PNG)

    listed = client.get("/api/admin/users", cookies=user["cookies"]).json()
    assert listed["total"] >= 2
    mine = next(u for u in listed["users"] if u["id"] == victim["id"])
    assert mine["email"].endswith("@example.test")
    assert mine["counts"]["pins"] == 1
    assert mine["isBlocked"] is False and mine["emailVerified"] is True

    # поиск по имени (кириллица) и по email
    by_name = client.get(
        "/api/admin/users", params={"q": "нарушитель"}, cookies=user["cookies"]
    ).json()
    assert [u["id"] for u in by_name["users"]] == [victim["id"]]

    detail = client.get(
        f"/api/admin/users/{victim['id']}", cookies=user["cookies"]
    ).json()
    assert detail["displayName"] == "Нарушитель"
    assert len(detail["recentPins"]) == 1
    assert client.get(
        "/api/admin/users/no-such-user", cookies=user["cookies"]
    ).status_code == 404


def test_user_block_unblock_and_self_guard(client, user, register):
    victim = _other(client, register)
    url = f"/api/admin/users/{victim['id']}/action"

    assert client.post(url, json={"action": "block"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_blocked from users where id = ?", (victim["id"],))[0]["is_blocked"] == 1
    # сессия забаненного больше ничего не открывает
    assert client.get("/api/auth/me", cookies=victim["cookies"]).status_code == 401

    assert client.post(url, json={"action": "unblock"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_blocked from users where id = ?", (victim["id"],))[0]["is_blocked"] == 0

    # себя банить и удалять нельзя
    assert client.post(
        f"/api/admin/users/{user['id']}/action",
        json={"action": "block"}, cookies=user["cookies"],
    ).status_code == 400
    assert client.post(
        f"/api/admin/users/{user['id']}/action",
        json={"action": "delete"}, cookies=user["cookies"],
    ).status_code == 400
    # неизвестное действие и несуществующий пользователь
    assert client.post(url, json={"action": "explode"}, cookies=user["cookies"]).status_code == 400
    assert client.post(
        "/api/admin/users/no-such/action", json={"action": "block"}, cookies=user["cookies"]
    ).status_code == 404


def test_user_verify_unverify(client, user, register):
    victim = _other(client, register)
    url = f"/api/admin/users/{victim['id']}/action"
    assert client.post(url, json={"action": "unverify"}, cookies=user["cookies"]).status_code == 200
    assert db("select email_verified from users where id = ?", (victim["id"],))[0]["email_verified"] == 0
    assert client.post(url, json={"action": "verify"}, cookies=user["cookies"]).status_code == 200
    assert db("select email_verified from users where id = ?", (victim["id"],))[0]["email_verified"] == 1


def test_user_delete_erases_and_audits(client, user, register):
    victim = _other(client, register)
    pin = upload({"client": client, "cookies": victim["cookies"]}, content=PNG).json()["pin"]

    resp = client.post(
        f"/api/admin/users/{victim['id']}/action",
        json={"action": "delete"}, cookies=user["cookies"],
    )
    assert resp.status_code == 200
    assert db("select id from users where id = ?", (victim["id"],)) == []
    assert db("select id from pins where id = ?", (pin["id"],)) == []

    audit = client.get("/api/admin/audit", cookies=user["cookies"]).json()["audit"]
    entry = next(a for a in audit if a["action"] == "user.delete" and a["targetId"] == victim["id"])
    assert entry["targetType"] == "user"
    assert entry["actorEmail"]


def test_pin_hide_unhide_delete(client, user, register):
    pin = upload(user, content=PNG, title="Скрываемый пин").json()["pin"]
    other = _other(client, register)
    # открытая жалоба на пин: unhide обязан её погасить
    client.post(
        "/api/reports",
        json={"target_type": "pin", "target_id": pin["id"], "reason": "spam"},
        cookies=other["cookies"],
    )

    listed = client.get("/api/admin/pins", params={"q": "Скрываемый"}, cookies=user["cookies"]).json()
    mine = next(p for p in listed["pins"] if p["id"] == pin["id"])
    assert mine["isHidden"] is False and mine["reportsCount"] == 1
    assert mine["authorEmail"]

    url = f"/api/admin/pins/{pin['id']}/action"
    assert client.post(url, json={"action": "hide"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_hidden from pins where id = ?", (pin["id"],))[0]["is_hidden"] == 1
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404

    assert client.post(url, json={"action": "unhide"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_hidden from pins where id = ?", (pin["id"],))[0]["is_hidden"] == 0
    assert db(
        "select status from reports where target_id = ? and status = 'open'", (pin["id"],)
    ) == []

    assert client.post(url, json={"action": "delete"}, cookies=user["cookies"]).status_code == 200
    assert db("select id from pins where id = ?", (pin["id"],)) == []
    assert client.post(url, json={"action": "hide"}, cookies=user["cookies"]).status_code == 404


def test_group_hide_unhide_delete(client, user):
    group = client.post(
        "/api/groups", json={"title": "Админ-группа"}, cookies=user["cookies"]
    ).json()["group"]
    url = f"/api/admin/groups/{group['id']}/action"

    listed = client.get("/api/admin/groups", params={"q": "Админ-группа"}, cookies=user["cookies"]).json()
    assert listed["total"] == 1 and listed["groups"][0]["isHidden"] is False

    assert client.post(url, json={"action": "hide"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_hidden from communities where id = ?", (group["id"],))[0]["is_hidden"] == 1
    assert client.post(url, json={"action": "unhide"}, cookies=user["cookies"]).status_code == 200
    assert db("select is_hidden from communities where id = ?", (group["id"],))[0]["is_hidden"] == 0

    assert client.post(url, json={"action": "delete"}, cookies=user["cookies"]).status_code == 200
    assert db("select id from communities where id = ?", (group["id"],)) == []


def test_comment_delete_cascades(client, user, register):
    pin = upload(user, content=PNG).json()["pin"]
    other = _other(client, register)
    # текст уникальный: «верхний» встречается в test_comments.py, а база
    # общая на xdist-воркеры — поиск в админке ловил бы чужие строки
    top_text = "админский верхний"
    top_id = client.post(
        f"/api/pin/{pin['id']}/comments", json={"text": top_text}, cookies=other["cookies"]
    ).json()["id"]
    client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "ответ", "parent_id": top_id}, cookies=user["cookies"],
    )

    listed = client.get("/api/admin/comments", params={"q": top_text}, cookies=user["cookies"]).json()
    assert listed["total"] == 1
    assert listed["comments"][0]["author"]["id"] == other["id"]

    resp = client.post(
        f"/api/admin/comments/{top_id}/action",
        json={"action": "delete"}, cookies=user["cookies"],
    )
    assert resp.status_code == 200
    # родитель и ответ ушли вместе
    assert db("select id from comments where pin_id = ?", (pin["id"],)) == []
    assert client.post(
        f"/api/admin/comments/{top_id}/action",
        json={"action": "delete"}, cookies=user["cookies"],
    ).status_code == 404


def test_jobs_list_and_actions(client, user):
    now = time.time()
    with connection() as conn:
        conn.execute(
            "insert into jobs (id, kind, payload, status, run_at, attempts, max_attempts, last_error, created_at, updated_at) "
            "values ('admin-job-1', 'vectorize', '{}', 'failed', ?, 3, 3, 'boom', ?, ?)",
            (now, now, now),
        )
    try:
        listed = client.get(
            "/api/admin/jobs", params={"status": "failed"}, cookies=user["cookies"]
        ).json()
        mine = next(j for j in listed["jobs"] if j["id"] == "admin-job-1")
        assert mine["kind"] == "vectorize" and mine["lastError"] == "boom"

        url = "/api/admin/jobs/admin-job-1/action"
        assert client.post(url, json={"action": "retry"}, cookies=user["cookies"]).status_code == 200
        row = db("select status, attempts from jobs where id = 'admin-job-1'")[0]
        assert row["status"] == "queued" and row["attempts"] == 0

        assert client.post(url, json={"action": "cancel"}, cookies=user["cookies"]).status_code == 200
        assert db("select status from jobs where id = 'admin-job-1'")[0]["status"] == "failed"

        assert client.post(url, json={"action": "delete"}, cookies=user["cookies"]).status_code == 200
        assert db("select id from jobs where id = 'admin-job-1'") == []
    finally:
        with connection() as conn:
            conn.execute("delete from jobs where id = 'admin-job-1'")


def test_system_info_has_no_secrets(client, user):
    data = client.get("/api/admin/system", cookies=user["cookies"]).json()
    assert set(data) == {
        "env", "ownerConfigured", "mail", "embeddings", "nemotron",
        "textModeration", "jobs", "storage", "migrations", "rateLimitDisabled",
    }
    assert data["migrations"] >= 1
    assert data["storage"]["dbBytes"] > 0
    # значения ключей наружу не уходят — только факт настройки
    assert set(data["mail"]) == {"transport", "configured", "verificationRequired"}


def test_audit_records_actions(client, user, register):
    victim = _other(client, register)
    client.post(
        f"/api/admin/users/{victim['id']}/action",
        json={"action": "block"}, cookies=user["cookies"],
    )
    audit = client.get("/api/admin/audit", cookies=user["cookies"]).json()["audit"]
    entry = next(
        a for a in audit
        if a["action"] == "user.block" and a["targetId"] == victim["id"]
    )
    assert entry["targetType"] == "user"
    assert entry["createdAt"]
