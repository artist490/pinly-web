# Смысловой поиск: точные совпадения первыми, смысловые — добивкой; без ключа
# и без вектора — просто пустая добивка, сбой не ломает поиск.

import pytest

from backend import pins as pins_module
from backend.embeddings import store as vector_store

from conftest import PNG, upload


@pytest.fixture
def embeddings_stub(monkeypatch):
    """Ключ включён, embed_texts подменён: запросу отдаём его же «вектор»."""
    monkeypatch.setenv("EMBED_API_KEY", "test-key")

    async def fake_embed(texts):
        # вектор прост: запрос с «уютная» — одно направление, остальное — другое
        return [[1.0, 0.0] if "уютная" in t else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(pins_module, "embed_texts", fake_embed)
    return fake_embed


def test_semantic_fills_after_exact(client, user, embeddings_stub):
    exact = upload(user, content=PNG, title="Уютная спальня").json()["pin"]["id"]
    semantic = upload(user, content=PNG, title="Комната для отдыха").json()["pin"]["id"]
    vector_store.items = [
        {"pin": {"id": semantic}, "vector": [1.0, 0.02]},
        # нерелевантный пин с другим направлением — за порогом
        {"pin": {"id": "up-far"}, "vector": [0.0, 1.0]},
    ]
    try:
        res = client.get("/api/user-pins?q=уютная%20спальня&limit=6").json()["pins"]
        ids = [p["id"] for p in res]
        assert exact in ids and semantic in ids  # база общая на воркер: соседи тоже находятся
        assert ids.index(exact) < ids.index(semantic)  # точное раньше смыслового
        assert "up-far" not in ids  # за порогом схожести
    finally:
        vector_store.items = []


def test_semantic_without_key_search_still_works(client, user, monkeypatch):
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    exact = upload(user, content=PNG, title="Уютная спальня").json()["pin"]["id"]
    res = client.get("/api/user-pins?q=спальня").json()["pins"]
    assert exact in [p["id"] for p in res]


def test_semantic_failure_is_silent(client, user, embeddings_stub, monkeypatch):
    """Сбой эмбеддера не роняет поиск: точные совпадения уже отданы."""
    async def broken(_texts):
        raise RuntimeError("провайдер лёг")

    monkeypatch.setattr(pins_module, "embed_texts", broken)
    exact = upload(user, content=PNG, title="Уютная спальня").json()["pin"]["id"]
    res = client.get("/api/user-pins?q=спальня")
    assert res.status_code == 200
    assert exact in [p["id"] for p in res.json()["pins"]]


def test_semantic_excludes_exact_duplicates(client, user, embeddings_stub):
    """Пин, найденный по подстроке, не дублируется в смысловой части."""
    exact = upload(user, content=PNG, title="Спальня мечты").json()["pin"]["id"]
    vector_store.items = [{"pin": {"id": exact}, "vector": [0.5, 1.0]}]
    try:
        res = client.get("/api/user-pins?q=спальня&limit=6").json()["pins"]
        assert [p["id"] for p in res].count(exact) == 1
    finally:
        vector_store.items = []
