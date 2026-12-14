# Похожие пины: векторное сходство, фолбэк по категории, фильтр видимости и
# публичность маршрута.

import asyncio

import pytest

from backend import pins as pins_module
from backend.db import connection
from backend.embeddings import store as vector_store

from conftest import PNG, upload


def _drain():
    with connection() as conn:
        conn.execute("update jobs set run_at = 0 where status = 'queued'")
    return asyncio.run(_run())


async def _run():
    from backend import jobs

    return await jobs.run_pending()


def test_similar_by_vector_order_and_visibility(client, user, monkeypatch):
    """С вектором: кандидаты берутся из индекса, скрытый пин не показывается,
    порядок — по убыванию схожести."""
    # векторизация выключена: индекс подделываем руками, чтобы не звать модель
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Целевой").json()["pin"]["id"]
    near = upload(user, content=PNG, title="Ближний").json()["pin"]["id"]
    far = upload(user, content=PNG, title="Дальний").json()["pin"]["id"]
    hidden = upload(user, content=PNG, title="Скрытый").json()["pin"]["id"]

    # индекс: близость совпадает с порядком имён
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        {"pin": {"id": near}, "vector": [0.99, 0.14], "kind": "text"},
        {"pin": {"id": far}, "vector": [0.0, 1.0], "kind": "text"},
        {"pin": {"id": hidden}, "vector": [1.0, 0.01], "kind": "text"},
    ]
    try:
        # «скрытый» действительно скрыт (как после авто-модерации)
        with connection() as conn:
            conn.execute("update pins set is_hidden = 1 where id = ?", (hidden,))

        res = client.get(f"/api/pin/{target}/similar")
        assert res.status_code == 200
        ids = [p["id"] for p in res.json()["pins"]]
        assert near in ids
        assert hidden not in ids  # скрытый не существует для выборок
        assert near == ids[0]  # порядок по убыванию схожести
    finally:
        vector_store.items = []


def _no_vectors(monkeypatch):
    """Выключить все источники векторов: text и image.

    Локальная модель включается просто наличием весов, поэтому
    spare-only trivial mock embed_texts уже не выключает вектор: pin'у
    достаётся вектор картинки."""
    async def no_embed(_texts):
        return None

    monkeypatch.setattr(pins_module, "embed_texts", no_embed)
    monkeypatch.setattr(pins_module, "embed_image", lambda data: None)
    monkeypatch.setattr(pins_module, "embeddings_enabled", lambda: False)


def test_similar_fallback_by_category(client, user, monkeypatch):
    """Без вектора: та же категория, свежие сверху; без категории — любые."""
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Целевой", category="Интерьер").json()["pin"]["id"]
    same_cat = upload(user, content=PNG, title="Та же категория", category="Интерьер").json()["pin"]["id"]
    other_cat = upload(user, content=PNG, title="Другая", category="Еда").json()["pin"]["id"]

    res = client.get(f"/api/pin/{target}/similar").json()["pins"]
    ids = [p["id"] for p in res]
    assert same_cat in ids
    assert other_cat not in ids


def test_similar_public_route_no_pin(client):
    """Несуществующий пин — пустой список, а не 404: блок просто не рисуется."""
    assert client.get("/api/pin/up-nope/similar").json() == {"pins": []}


def test_similar_excludes_self(client, user, monkeypatch):
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Целевой").json()["pin"]["id"]
    ids = [p["id"] for p in client.get(f"/api/pin/{target}/similar").json()["pins"]]
    assert target not in ids
