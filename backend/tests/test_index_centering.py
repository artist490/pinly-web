# Центрирование векторного индекса: автоцентрирование при load(), центрирование
# при появлении второго вектора в upsert(), идемпотентность и общий текст пина.

import json

import pytest

from backend import embeddings
from backend.embeddings import VectorStore


def _store_payload(items, means=None):
    payload = {
        "version": embeddings.STORE_VERSION,
        "model": "test-model",
        "dim": 4,
        "items": items,
    }
    if means is not None:
        payload["means"] = means
    return payload


def _patch_model(monkeypatch):
    monkeypatch.setattr(embeddings, "embed_model", lambda: "test-model")
    monkeypatch.setattr(embeddings, "embed_dimensions", lambda: 4)


def test_load_centers_v4_index_without_means(tmp_path, monkeypatch):
    """Старый v4-индекс без means центрируется в памяти при загрузке."""
    _patch_model(monkeypatch)
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "vectors.json")
    monkeypatch.setattr(embeddings, "SEED_PATH", tmp_path / "no-seed.json")
    raw_a = [1.0, 0.0, 0.0, 0.0]
    raw_b = [0.0, 1.0, 0.0, 0.0]
    (tmp_path / "vectors.json").write_text(
        json.dumps(
            _store_payload(
                [
                    {"pin": {"id": "up-1"}, "vector": list(raw_a), "kind": "text"},
                    {"pin": {"id": "up-2"}, "vector": list(raw_b), "kind": "text"},
                ]
            )
        ),
        encoding="utf-8",
    )
    store = VectorStore()
    store.load()
    assert "text" in store.means
    assert len(store.means["text"]) == 4
    centered = [it["vector"] for it in store.items]
    # векторы изменены и отнормированы
    assert centered[0] != raw_a
    for vec in centered:
        norm = sum(v * v for v in vec) ** 0.5
        assert norm == pytest.approx(1.0)
    # среднее центрированных векторов нулевое
    for i in range(4):
        assert sum(vec[i] for vec in centered) / 2 == pytest.approx(0.0, abs=1e-9)
    # повторное центрирование не портит пространство
    snapshot = [it["vector"][:] for it in store.items]
    embeddings.add_centering(store)
    for before, item in zip(snapshot, store.items):
        assert item["vector"] == pytest.approx(before)


def test_load_keeps_existing_means_without_double_centering(tmp_path, monkeypatch):
    _patch_model(monkeypatch)
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "vectors.json")
    monkeypatch.setattr(embeddings, "SEED_PATH", tmp_path / "no-seed.json")
    items = [
        {"pin": {"id": "up-1"}, "vector": [0.6, 0.8, 0.0, 0.0], "kind": "text"},
        {"pin": {"id": "up-2"}, "vector": [-0.6, -0.8, 0.0, 0.0], "kind": "text"},
    ]
    (tmp_path / "vectors.json").write_text(
        json.dumps(_store_payload(items, means={"text": [0.1, 0.2, 0.0, 0.0]})),
        encoding="utf-8",
    )
    store = VectorStore()
    store.load()
    assert store.items[0]["vector"] == pytest.approx([0.6, 0.8, 0.0, 0.0])
    assert store.items[1]["vector"] == pytest.approx([-0.6, -0.8, 0.0, 0.0])


def test_seed_without_means_is_centered_on_load(tmp_path, monkeypatch):
    _patch_model(monkeypatch)
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "missing.json")
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps(
            _store_payload(
                [
                    {"pin": {"id": "ov-1"}, "vector": [1.0, 0.0, 0.0, 0.0], "kind": "text"},
                    {"pin": {"id": "ov-2"}, "vector": [0.0, 1.0, 0.0, 0.0], "kind": "text"},
                ]
            )
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(embeddings, "SEED_PATH", seed)
    store = VectorStore()
    store.load()
    assert "text" in store.means
    assert store.items[0]["vector"] != pytest.approx([1.0, 0.0, 0.0, 0.0])


def test_upsert_centers_when_second_vector_appears():
    store = VectorStore()
    store.upsert({"id": "up-1"}, [1.0, 0.0, 0.0, 0.0], "text")
    # один вектор — среднее вырождено, не центрируем
    assert store.means == {}
    assert store.vector_of("up-1", "text") == [1.0, 0.0, 0.0, 0.0]

    store.upsert({"id": "up-2"}, [0.0, 1.0, 0.0, 0.0], "text")
    assert "text" in store.means
    for vec in (store.vector_of("up-1", "text"), store.vector_of("up-2", "text")):
        norm = sum(v * v for v in vec) ** 0.5
        assert norm == pytest.approx(1.0)
    mean = store.means["text"][:]

    # третий вектор центрируется тем же средним, среднее не меняется
    store.upsert({"id": "up-3"}, [0.0, 0.0, 1.0, 0.0], "text")
    assert store.means["text"] == pytest.approx(mean)
    expected = embeddings.center_vector([0.0, 0.0, 1.0, 0.0], mean)
    assert store.vector_of("up-3", "text") == pytest.approx(expected)
    # повторное центрирование вида ничего не меняет
    snapshot = [it["vector"][:] for it in store.items]
    embeddings.add_centering(store)
    for before, item in zip(snapshot, store.items):
        assert item["vector"] == pytest.approx(before)


def test_upsert_image_kind_centers_independently_from_text():
    store = VectorStore()
    store.upsert({"id": "up-1"}, [1.0, 0.0, 0.0, 0.0], "text")
    store.upsert({"id": "up-2"}, [0.0, 1.0, 0.0, 0.0], "text")
    text_mean = store.means["text"][:]
    store.upsert({"id": "up-1"}, [1.0, 0.0, 0.0, 0.0], "image")
    assert "image" not in store.means
    store.upsert({"id": "up-2"}, [0.0, 1.0, 0.0, 0.0], "image")
    assert "image" in store.means
    assert store.means["text"] == pytest.approx(text_mean)


def test_vectors_of_returns_all_kinds():
    store = VectorStore()
    store.upsert({"id": "up-1"}, [1.0, 0.0], "text")
    store.upsert({"id": "up-1"}, [0.0, 1.0], "image")
    vectors = store.vectors_of("up-1")
    assert set(vectors) == {"text", "image"}
    assert store.vectors_of("up-missing") == {}


def test_pin_text_shared_format():
    pin = {
        "title": "Уютная спальня",
        "tags": ["интерьер", "дерево", "свет", "минимализм", "тепло", "лишний"],
        "description": "  " + "о" * 200,
        "category": "Интерьер",
    }
    text = embeddings.pin_text(pin)
    parts = text.split(". ")
    assert parts[0] == "Уютная спальня"
    assert parts[1:6] == ["интерьер", "дерево", "свет", "минимализм", "тепло"]
    assert parts[6] == "о" * 120
    assert parts[-1] == "Интерьер"
    assert "лишний" not in text
    # пустые поля не оставляют висящих разделителей
    assert embeddings.pin_text({"title": "Пусто"}) == "Пусто"
