# Похожие пины: векторное сходство, пороги по парам видов, фолбэк по категории
# и тегам, фильтр видимости и публичность маршрута.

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


def _reset_store():
    vector_store.items = []
    vector_store.means = {}


def test_similar_by_vector_order_and_visibility(client, user, monkeypatch):
    """С вектором: кандидаты берутся из индекса, скрытый и отсутствующий в БД
    пин не показываются, порядок — по убыванию схожести."""
    # векторизация выключена: индекс подделываем руками, чтобы не звать модель
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Целевой").json()["pin"]["id"]
    near = upload(user, content=PNG, title="Ближний").json()["pin"]["id"]
    far = upload(user, content=PNG, title="Дальний").json()["pin"]["id"]
    hidden = upload(user, content=PNG, title="Скрытый").json()["pin"]["id"]

    # индекс: близость совпадает с порядком имён; ghost в БД отсутствует
    _reset_store()
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        {"pin": {"id": near}, "vector": [0.99, 0.14], "kind": "text"},
        {"pin": {"id": far}, "vector": [0.0, 1.0], "kind": "text"},
        {"pin": {"id": hidden}, "vector": [1.0, 0.01], "kind": "text"},
        {"pin": {"id": "up-ghost"}, "vector": [1.0, 0.0], "kind": "text"},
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
        assert "up-ghost" not in ids  # нет в БД — не отдаём
        assert near == ids[0]  # порядок по убыванию схожести
    finally:
        _reset_store()


def test_similar_fallback_by_category(client, user, monkeypatch):
    """Без вектора: та же категория, свежие сверху; другая категория без
    общих тегов не попадает."""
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


def test_similar_text_image_pair_uses_cross_threshold_when_centered(client, user, monkeypatch):
    """Центрированный индекс: пара text↔image проходит с порогом 0.05,
    а text↔text шум (~0.1) не проходит порог 0.25."""
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Цель", category="Кат-Цель").json()["pin"]["id"]
    image_pin = upload(user, content=PNG, title="Картинка", category="Кат-Img").json()["pin"]["id"]
    noise_pin = upload(user, content=PNG, title="Шум", category="Кат-Шум").json()["pin"]["id"]

    _reset_store()
    vector_store.means = {"text": [0.0, 0.0], "image": [0.0, 0.0]}
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        # косинус с целью ровно 0.08: выше cross 0.05, ниже сырого 0.25
        {"pin": {"id": image_pin}, "vector": [0.08, 0.9968], "kind": "image"},
        # текстовый шум с косинусом 0.1: ниже text-text 0.25
        {"pin": {"id": noise_pin}, "vector": [0.1, 0.995], "kind": "text"},
    ]
    try:
        ids = [p["id"] for p in client.get(f"/api/pin/{target}/similar").json()["pins"]]
        assert image_pin in ids
        assert noise_pin not in ids
    finally:
        _reset_store()


def test_similar_raw_index_uses_raw_thresholds(client, user, monkeypatch):
    """Без means (нецентрированный индекс) тот же text↔image косинус 0.08
    не проходит сырой порог 0.25 — шум не попадает в выдачу."""
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Цель", category="Кат-Цель-2").json()["pin"]["id"]
    image_pin = upload(user, content=PNG, title="Картинка", category="Кат-Img-2").json()["pin"]["id"]
    text_pin = upload(user, content=PNG, title="Текст", category="Кат-Текст-2").json()["pin"]["id"]

    _reset_store()
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        {"pin": {"id": image_pin}, "vector": [0.08, 0.9968], "kind": "image"},
        # сырой text-text порог 0.6: 0.4 не проходит
        {"pin": {"id": text_pin}, "vector": [0.4, 0.9165], "kind": "text"},
    ]
    try:
        ids = [p["id"] for p in client.get(f"/api/pin/{target}/similar").json()["pins"]]
        assert image_pin not in ids
        assert text_pin not in ids
    finally:
        _reset_store()


def test_similar_falls_back_when_vector_candidates_empty(client, user, monkeypatch):
    """Вектор есть, но после порога/БД кандидатов нет — работает фолбэк по
    категории и пересечению тегов; общие теги важнее категории."""
    _no_vectors(monkeypatch)
    target = upload(
        user, content=PNG, title="Цель", category="Кат-Фолбэк", tags="дерево, свет"
    ).json()["pin"]["id"]
    tag_match = upload(
        user, content=PNG, title="Теги", category="Кат-Другая-Ф", tags="дерево, свет, камень"
    ).json()["pin"]["id"]
    cat_match = upload(
        user, content=PNG, title="Категория", category="Кат-Фолбэк", tags="камень"
    ).json()["pin"]["id"]
    far = upload(
        user, content=PNG, title="Далёкий", category="Кат-Фар-Ф", tags=""
    ).json()["pin"]["id"]

    _reset_store()
    vector_store.means = {"text": [0.0, 0.0], "image": [0.0, 0.0]}
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        # ниже порога 0.25 — кандидатом не становится
        {"pin": {"id": far}, "vector": [0.0, 1.0], "kind": "text"},
    ]
    try:
        ids = [p["id"] for p in client.get(f"/api/pin/{target}/similar").json()["pins"]]
        assert tag_match in ids and cat_match in ids and far not in ids
        assert ids.index(tag_match) < ids.index(cat_match)  # больше общих тегов — выше
    finally:
        _reset_store()


def test_similar_fallback_tag_overlap_without_category(client, user, monkeypatch):
    """Пустая категория не превращается в «любые свежие»: без категории и
    общих тегов выдача пуста."""
    _no_vectors(monkeypatch)
    target = upload(
        user, content=PNG, title="Без категории", category="", tags=""
    ).json()["pin"]["id"]
    unrelated = upload(
        user, content=PNG, title="Посторонний", category="Кат-Посторонний", tags="еда"
    ).json()["pin"]["id"]

    ids = [p["id"] for p in client.get(f"/api/pin/{target}/similar").json()["pins"]]
    assert unrelated not in ids
    assert target not in ids


def test_similar_respects_limit_and_has_no_duplicates(client, user, monkeypatch):
    _no_vectors(monkeypatch)
    target = upload(user, content=PNG, title="Цель", category="Кат-Лимит").json()["pin"]["id"]
    candidates = [
        upload(user, content=PNG, title=f"Кандидат {i}", category=f"Кат-Л-{i}").json()["pin"]["id"]
        for i in range(5)
    ]
    _reset_store()
    vector_store.means = {"text": [0.0, 0.0], "image": [0.0, 0.0]}
    vector_store.items = [
        {"pin": {"id": target}, "vector": [1.0, 0.0], "kind": "text"},
        *[
            {"pin": {"id": pid}, "vector": [1.0, 0.05 * (i + 1)], "kind": "text"}
            for i, pid in enumerate(candidates)
        ],
        # один пин двумя видами не должен задваиваться в выдаче
        {"pin": {"id": candidates[0]}, "vector": [1.0, 0.01], "kind": "image"},
    ]
    try:
        pins = client.get(f"/api/pin/{target}/similar?limit=2").json()["pins"]
        ids = [p["id"] for p in pins]
        assert len(ids) == 2
        assert len(set(ids)) == len(ids)
        assert target not in ids
    finally:
        _reset_store()
