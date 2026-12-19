# История поиска и профиль вкуса: запись, дедупликация, лимит, приватность
# (удаление аккаунта/очистка/экспорт/TTL), затухание профиля.
# Эмбеддинги подменяются monkeypatch — сеть и модель не нужны.

import math
import time

import pytest

from backend import accounts, embeddings, erasure, maintenance, search_history
from backend.db import connection
from backend.routers import search_history as sh_router

V4 = [1.0, 0.0, 0.0, 0.0]


@pytest.fixture
def fake_embeddings(monkeypatch):
    """Включённая поддельная модель размерности 4."""

    async def embed_texts(texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setattr(embeddings, "embeddings_enabled", lambda: True)
    monkeypatch.setattr(embeddings, "embed_model", lambda: "test-model")
    monkeypatch.setattr(embeddings, "embed_dimensions", lambda: 4)
    monkeypatch.setattr(embeddings, "embed_texts", embed_texts)
    return "test-model"


def _rows(user_id):
    with connection() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "select * from search_history where user_id = ? order by id", (user_id,)
            ).fetchall()
        ]


def test_anonymous_post_returns_204_and_writes_nothing(client):
    res = client.post("/api/search/history", json={"kind": "text", "query": "кот"})
    assert res.status_code == 204
    with connection() as conn:
        assert conn.execute("select count(*) from search_history").fetchone()[0] == 0


def test_text_search_recorded_dedup_and_list_shape(client, user, fake_embeddings):
    cookies = user["cookies"]
    res = client.post(
        "/api/search/history",
        json={"kind": "text", "query": "  КОТ   в доме ", "category": "Интерьер"},
        cookies=cookies,
    )
    assert res.status_code == 204
    # повтор с другим регистром/пробелами — та же запись
    client.post(
        "/api/search/history",
        json={"kind": "text", "query": "кот в доме"},
        cookies=cookies,
    )
    rows = _rows(user["id"])
    assert len(rows) == 1
    assert rows[0]["uses"] == 2
    assert rows[0]["query"] == "кот в доме"
    assert rows[0]["model"] == "test-model" and rows[0]["dim"] == 4
    assert rows[0]["vector"]  # вектор сохранён

    listed = client.get("/api/search/history", cookies=cookies)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert set(item) == {"id", "kind", "query", "category", "createdAt", "lastUsedAt", "uses"}
    assert item["uses"] == 2 and item["kind"] == "text"
    assert "vector" not in item


def test_image_search_recorded_and_validated(client, user, fake_embeddings):
    cookies = user["cookies"]
    ok = client.post(
        "/api/search/history",
        json={"kind": "image", "vector": V4},
        cookies=cookies,
    )
    assert ok.status_code == 204
    rows = _rows(user["id"])
    assert len(rows) == 1 and rows[0]["kind"] == "image" and rows[0]["query"] == ""

    # нет вектора / неверная длина / не числа
    assert client.post(
        "/api/search/history", json={"kind": "image"}, cookies=cookies
    ).status_code == 400
    assert client.post(
        "/api/search/history", json={"kind": "image", "vector": [1.0, 0.0]}, cookies=cookies
    ).status_code == 400
    assert client.post(
        "/api/search/history",
        content='{"kind":"image","vector":[NaN,0,0,0]}',
        headers={"Content-Type": "application/json"},
        cookies=cookies,
    ).status_code in (400, 422)


def test_validation_bad_kind_empty_and_long_query(client, user, fake_embeddings):
    cookies = user["cookies"]
    assert client.post(
        "/api/search/history", json={"kind": "video", "query": "x"}, cookies=cookies
    ).status_code == 400
    assert client.post(
        "/api/search/history", json={"kind": "text", "query": "   "}, cookies=cookies
    ).status_code == 400
    long_query = "a" * 250
    assert client.post(
        "/api/search/history", json={"kind": "text", "query": long_query}, cookies=cookies
    ).status_code == 204
    rows = _rows(user["id"])
    assert len(rows) == 1 and len(rows[0]["query"]) == 200


def test_text_embedding_failure_does_not_break_record(client, user, monkeypatch):
    async def boom(texts):
        raise RuntimeError("model down")

    monkeypatch.setattr(embeddings, "embeddings_enabled", lambda: True)
    monkeypatch.setattr(embeddings, "embed_model", lambda: "test-model")
    monkeypatch.setattr(embeddings, "embed_dimensions", lambda: 4)
    monkeypatch.setattr(embeddings, "embed_texts", boom)
    res = client.post(
        "/api/search/history", json={"kind": "text", "query": "закат"}, cookies=user["cookies"]
    )
    assert res.status_code == 204
    rows = _rows(user["id"])
    assert len(rows) == 1 and rows[0]["vector"] == "" and rows[0]["query"] == "закат"


def test_rate_limit(client, user, fake_embeddings, monkeypatch):
    monkeypatch.setattr(sh_router, "SEARCH_HISTORY_RATE_LIMIT", 2)
    cookies = user["cookies"]
    for i in range(2):
        assert client.post(
            "/api/search/history", json={"kind": "text", "query": f"запрос {i}"}, cookies=cookies
        ).status_code == 204
    assert client.post(
        "/api/search/history", json={"kind": "text", "query": "третий"}, cookies=cookies
    ).status_code == 429


def test_record_limit_50_keeps_newest(user):
    uid = user["id"]
    now = time.time()
    with connection() as conn:
        for i in range(55):
            search_history.record(
                conn, uid, "text", f"q{i}", [1.0, 0.0], model="m", dim=2, now=now + i
            )
    rows = _rows(uid)
    assert len(rows) == 50
    queries = {r["query"] for r in rows}
    assert "q0" not in queries and "q54" in queries


def test_delete_clears_only_own(client, user, register, fake_embeddings):
    other = register()
    other_id = other.json()["user"]["id"]
    client.post(
        "/api/search/history", json={"kind": "text", "query": "моё"}, cookies=user["cookies"]
    )
    client.post(
        "/api/search/history",
        json={"kind": "text", "query": "чужое"},
        cookies=other.cookies,
    )
    assert client.delete("/api/search/history", cookies=user["cookies"]).status_code == 204
    assert _rows(user["id"]) == []
    assert len(_rows(other_id)) == 1
    # без сессии — 401
    assert client.delete("/api/search/history").status_code == 401
    assert client.get("/api/search/history").status_code == 401


def test_erase_account_removes_search_history(client, user, fake_embeddings):
    client.post(
        "/api/search/history", json={"kind": "text", "query": "удалить"}, cookies=user["cookies"]
    )
    assert len(_rows(user["id"])) == 1
    row = accounts.user_by_id(user["id"])
    erasure.erase_account(row)
    assert _rows(user["id"]) == []


def test_export_contains_search_history_without_vector(client, user, register, fake_embeddings):
    other = register()
    client.post(
        "/api/search/history",
        json={"kind": "text", "query": "экспорт", "category": "Природа"},
        cookies=user["cookies"],
    )
    client.post(
        "/api/search/history",
        json={"kind": "text", "query": "чужой экспорт"},
        cookies=other.cookies,
    )
    data = client.get("/api/auth/export", cookies=user["cookies"]).json()
    history = data["searchHistory"]
    assert len(history) == 1
    item = history[0]
    assert item["query"] == "экспорт" and item["category"] == "Природа"
    assert item["kind"] == "text" and item["uses"] == 1
    assert "vector" not in item and "query_hash" not in item


def test_taste_profile_anonymous_and_user(client, user, fake_embeddings):
    anon = client.get("/api/taste/profile").json()
    assert anon == {
        "userId": None,
        "likeIds": [],
        "saveIds": [],
        "hideIds": [],
        "search": {
            "vector": None,
            "count": 0,
            "lastUsedAt": None,
            "model": None,
            "dim": 0,
            "version": "0",
        },
    }
    client.post(
        "/api/search/history", json={"kind": "text", "query": "пейзаж"}, cookies=user["cookies"]
    )
    data = client.get("/api/taste/profile", cookies=user["cookies"]).json()
    assert data["userId"] == user["id"]
    assert data["likeIds"] == [] and data["saveIds"] == []
    search = data["search"]
    assert search["count"] == 1
    assert search["model"] == "test-model" and search["dim"] == 4
    assert len(search["vector"]) == 4
    assert abs(math.sqrt(sum(v * v for v in search["vector"])) - 1.0) < 1e-6
    assert search["version"] != "0" and search["lastUsedAt"] is not None


def test_build_profile_decay_version_and_incompatible_model(user, monkeypatch):
    uid = user["id"]
    now = time.time()
    monkeypatch.setattr(embeddings, "embeddings_enabled", lambda: True)
    monkeypatch.setattr(embeddings, "embed_model", lambda: "m2")
    monkeypatch.setattr(embeddings, "embed_dimensions", lambda: 2)

    with connection() as conn:
        # чужая модель/размерность — игнорируется
        search_history.record(
            conn, uid, "text", "старое", [1.0, 0.0], model="m1", dim=2, now=now
        )
        p_ignored = search_history.build_profile(conn, uid, now=now)
        assert p_ignored["count"] == 0 and p_ignored["vector"] is None

        search_history.record(
            conn, uid, "text", "свежий", [0.0, 1.0], model="m2", dim=2, now=now
        )
        search_history.record(
            conn,
            uid,
            "text",
            "старый",
            [1.0, 0.0],
            model="m2",
            dim=2,
            now=now - 120 * 86400,
        )
        profile = search_history.build_profile(conn, uid, now=now)
        assert profile["count"] == 2
        # свежий запрос весит значительно больше старого (4 месяца — почти ноль)
        assert profile["vector"][1] > 0.95
        v1 = profile["version"]

        search_history.record(
            conn, uid, "image", None, [0.0, -1.0], model="m2", dim=2, now=now
        )
        v2 = search_history.build_profile(conn, uid, now=now)["version"]
        assert v2 != v1

        search_history.remove_all(conn, uid)
        empty = search_history.build_profile(conn, uid, now=now)
        assert empty["count"] == 0 and empty["vector"] is None


def test_build_profile_caps_single_entry_share(user, monkeypatch):
    uid = user["id"]
    now = time.time()
    monkeypatch.setattr(embeddings, "embeddings_enabled", lambda: True)
    monkeypatch.setattr(embeddings, "embed_model", lambda: "m")
    monkeypatch.setattr(embeddings, "embed_dimensions", lambda: 3)
    age = 2 * 86400
    with connection() as conn:
        search_history.record(
            conn, uid, "image", None, [1.0, 0.0, 0.0], model="m", dim=3, now=now
        )
        for i, name in enumerate(("a", "b"), start=1):
            vec = [0.0] * 3
            vec[i] = 1.0
            search_history.record(
                conn, uid, "text", name, vec, model="m", dim=3, now=now - age
            )
        profile = search_history.build_profile(conn, uid, now=now)
        w_old = math.exp(-2.0 / 14.0)
        total = 1.2 + 2 * w_old
        w_img = min(1.2, 0.3 * total)
        assert w_img < 1.2 and w_old < 0.3 * total
        expected = w_img / math.sqrt(w_img**2 + 2 * w_old**2)
        # вклад фото ограничен 30% исходной суммы весов
        assert abs(profile["vector"][0] - expected) < 1e-6


def test_build_profile_without_embeddings_does_not_crash(user, monkeypatch):
    uid = user["id"]
    monkeypatch.setattr(embeddings, "embeddings_enabled", lambda: False)
    with connection() as conn:
        # запись со старым вектором — профиль всё равно читается
        search_history.record(
            conn, uid, "text", "x", [0.5, 0.5], model="m", dim=2, now=time.time()
        )
        profile = search_history.build_profile(conn, uid)
    assert profile["count"] == 1 and profile["vector"] is not None


def test_maintenance_purges_old_search_history(user):
    uid = user["id"]
    now = time.time()
    with connection() as conn:
        search_history.record(
            conn, uid, "text", "старая", [1.0], model="m", dim=1, now=now - 120 * 86400
        )
        search_history.record(
            conn, uid, "text", "новая", [1.0], model="m", dim=1, now=now
        )
    maintenance.run()
    rows = _rows(uid)
    assert [r["query"] for r in rows] == ["новая"]
