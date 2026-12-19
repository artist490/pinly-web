# -*- coding: utf-8 -*-
"""«Похожие на доску»: усреднённый вектор пинов доски, видимость и секретность."""

import json

from backend import boards as boards_module
from backend import pins as pins_module
from backend.embeddings import store as vector_store

from conftest import PNG, upload


def _no_vectors(monkeypatch):
    async def no_embed(_texts):
        return None

    monkeypatch.setattr(pins_module, "embed_texts", no_embed)
    monkeypatch.setattr(pins_module, "embed_image", lambda data: None)
    monkeypatch.setattr(pins_module, "embeddings_enabled", lambda: False)


def _reset_store():
    vector_store.items = []
    vector_store.means = {}


def test_board_similar_uses_centroid_and_excludes_board(client, user, monkeypatch):
    _no_vectors(monkeypatch)
    p1 = upload(user, content=PNG, title="Основа 1").json()["pin"]["id"]
    p2 = upload(user, content=PNG, title="Основа 2").json()["pin"]["id"]
    near = upload(user, content=PNG, title="Близкий").json()["pin"]["id"]
    far = upload(user, content=PNG, title="Далёкий").json()["pin"]["id"]
    hidden = upload(user, content=PNG, title="Скрытый").json()["pin"]["id"]

    board = boards_module.create(user["id"], "Тестовая доска", False, False)["id"]
    boards_module.save_pin(user["id"], board, p1, json.dumps({"id": p1}))
    boards_module.save_pin(user["id"], board, p2, json.dumps({"id": p2}))

    _reset_store()
    vector_store.means = {"text": [0.0, 0.0], "image": [0.0, 0.0]}
    vector_store.items = [
        {"pin": {"id": p1}, "vector": [1.0, 0.0], "kind": "text"},
        {"pin": {"id": p2}, "vector": [0.99, 0.14], "kind": "text"},
        {"pin": {"id": near}, "vector": [1.0, 0.05], "kind": "text"},
        {"pin": {"id": far}, "vector": [0.0, 1.0], "kind": "text"},
        {"pin": {"id": hidden}, "vector": [1.0, 0.02], "kind": "text"},
        {"pin": {"id": "up-ghost"}, "vector": [1.0, 0.0], "kind": "text"},
    ]
    try:
        with connection_scope() as conn:
            conn.execute("update pins set is_hidden = 1 where id = ?", (hidden,))
        res = client.get(f"/api/boards/{board}/similar?limit=5")
        assert res.status_code == 200
        ids = [p["id"] for p in res.json()["pins"]]
        assert near in ids and ids[0] == near
        assert p1 not in ids and p2 not in ids
        assert far not in ids and hidden not in ids and "up-ghost" not in ids

        # секретная доска чужим/анонимам — 404, владельцу — 200
        assert boards_module.toggle_secret(user["id"], board) is True
        assert client.get(f"/api/boards/{board}/similar").status_code == 404
        own = client.get(f"/api/boards/{board}/similar", cookies=user["cookies"])
        assert own.status_code == 200 and near in [p["id"] for p in own.json()["pins"]]
    finally:
        _reset_store()


def test_board_similar_empty_board_and_missing(client, user):
    _reset_store()
    board = boards_module.create(user["id"], "Пустая доска", False, False)["id"]
    assert client.get(f"/api/boards/{board}/similar").json() == {"pins": []}
    assert client.get("/api/boards/no-such-board/similar").status_code == 404


def connection_scope():
    from backend.db import connection

    return connection()
