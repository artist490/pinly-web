# Тесты локальных эмбеддингов (ruCLIP): токенизатор, препроцессинг, контракт API.
#
# Сеть не нужна: веса лежат в backend/models/ruclip-b32 (в git — int8-ONNX).
# Если каталога нет (свежий клон без модели), тесты на инференс пропускаются,
# а тесты токенизатора и препроцессинга всё равно работают: они проверяют
# наш код, а не загрузку весов.

import json

import numpy as np
import pytest

from backend import embeddings
from backend.local_embed import tokenizer, weights
from backend.local_embed.preprocess import preprocess_bytes

WEIGHTS = weights.weights_present()
needs_weights = pytest.mark.skipif(not WEIGHTS, reason="нет весов ruCLIP в backend/models")


def _png(width: int = 32, height: int = 32, color=(200, 30, 40)) -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "PNG")
    return buffer.getvalue()


# --- токенизатор ---------------------------------------------------------


@needs_weights
def test_tokenizer_reads_youtokentome_model():
    tok = tokenizer.load(weights.models_dir() / weights.TOKENIZER)
    # config.json модели ruCLIP: vocab_size 49408 = 4 служебных + символы + склейки
    assert tok.vocab_size == 49408
    # порядок служебных токенов из последней строки bpe.model
    assert (tok.unk_id, tok.pad_id, tok.bos_id, tok.eos_id) == (1, 0, 2, 3)
    # маркер начала слова youtokentome — служебная «кодовая точка» 9601
    assert tok.space_id == 4


@needs_weights
def test_tokenizer_clip_input_is_seventy_seven_tokens():
    tok = tokenizer.load(weights.models_dir() / weights.TOKENIZER)
    ids = tok.encode_for_clip("уютная спальня")
    assert len(ids) == 77
    assert ids[0] == tok.bos_id
    # позиция eos меньше 77: модель берёт вектор по ней, а не по концу строки
    assert ids.index(tok.eos_id) < 77
    assert all(v == tok.pad_id for v in ids[ids.index(tok.eos_id) + 1 :])


@needs_weights
def test_tokenizer_marks_unknown_characters_as_unk():
    tok = tokenizer.load(weights.models_dir() / weights.TOKENIZER)
    # приватная область Unicode в корпусе не встречается — это гарантированно
    # незнакомые символы; серия таких склеивается в ОДИН unk, а не в два
    ids = tok.tokenize("кот \ue000\ue001")
    assert ids.count(tok.unk_id) == 1


@needs_weights
def test_tokenizer_is_deterministic_and_length_limited():
    tok = tokenizer.load(weights.models_dir() / weights.TOKENIZER)
    long_text = "торт " * 200
    ids = tok.encode_for_clip(long_text)
    assert len(ids) == 77  # обрезка до context-2 + bos/eos
    assert ids == tok.encode_for_clip(long_text)


# --- препроцессинг -------------------------------------------------------


def test_preprocess_shape_and_normalisation():
    tensor = preprocess_bytes(_png(400, 300))
    assert tensor.shape == (1, 3, 224, 224)
    assert tensor.dtype == np.float32
    # красный квадрат после нормализации CLIP: канал R — самый большой.
    # G и B сравнивать между собой нельзя: у них разные mean/std в норме CLIP.
    red, green, blue = (tensor[0, i].mean() for i in range(3))
    assert red > green and red > blue


def test_preprocess_survives_tiny_image():
    tensor = preprocess_bytes(_png(5, 7))
    assert tensor.shape == (1, 3, 224, 224)


def test_preprocess_rejects_garbage():
    with pytest.raises(Exception):
        preprocess_bytes(b"not an image at all")


# --- энкодер -------------------------------------------------------------


@needs_weights
def test_encoder_vectors_are_normalised_and_dim_512():
    enc = embeddings.local_embed.encoder()
    text = enc.text_vectors(["уютная спальня", "торт"])
    image = enc.image_vectors([_png(), _png(color=(20, 20, 220))])
    assert text.shape == (2, 512)
    assert image.shape == (2, 512)
    assert np.allclose(np.linalg.norm(text, axis=1), 1.0, atol=1e-4)
    assert np.allclose(np.linalg.norm(image, axis=1), 1.0, atol=1e-4)


@needs_weights
def test_encoder_matches_colour_words_with_colour_images():
    """Смысловая проверка без размеченных данных: красный квадрат ближе к
    «красный», чем к «синий», и наоборот. Ловит перепутанные башни и шкалу."""
    enc = embeddings.local_embed.encoder()
    labels = ["красный квадрат", "синий квадрат"]
    text = enc.text_vectors(labels)
    red = enc.image_vector(_png(color=(220, 20, 20)))
    blue = enc.image_vector(_png(color=(20, 20, 220)))
    assert float(red @ text[0]) > float(red @ text[1])
    assert float(blue @ text[1]) > float(blue @ text[0])


@needs_weights
def test_encoder_batch_equals_single():
    """Вектор строки не должен зависеть от соседей по батчу.

    Побайтового равенства тут не будет: int8-модель считает масштабы активаций
    на весь батч, поэтому числа расходятся в третьем знаке. Сравниваем по
    косинусу — именно он участвует в выдаче.
    """
    enc = embeddings.local_embed.encoder()
    batch = enc.text_vectors(["торт", "кошка"])
    single = enc.text_vectors(["кошка"])
    assert float(batch[1] @ single[0]) > 0.995


# --- хранилище и контракт -------------------------------------------------


def test_store_records_model_dim_and_version(tmp_path, monkeypatch):
    """Индекс обязан помнить модель, размерность и средние: Node выбрасывает чужой."""
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "vectors.json")
    store = embeddings.VectorStore()
    # Один вектор вида — центрирование не применяется (среднее вырождено):
    # иначе после вычитания среднего остаётся ноль и косинус всегда 0.
    rng = np.random.default_rng(7)
    raw = rng.normal(0, 0.05, 512).tolist()
    store.items = [{"pin": {"id": "up-1"}, "vector": raw, "kind": "image"}]
    embeddings.add_centering(store)
    assert store.means == {}
    assert store.items[0]["vector"] == raw
    store.save()
    saved = json.loads((tmp_path / "vectors.json").read_text(encoding="utf-8"))
    assert saved["version"] == embeddings.STORE_VERSION == 4
    assert saved["model"] == embeddings.embed_model()
    assert saved["dim"] == embeddings.embed_dimensions() == 512
    # средних нет: центрирование не применялось
    assert saved["means"] == {}
    assert store.count("image") == 1 and store.count("text") == 0


def test_upsert_centers_new_vector_when_index_is_centered():
    """Новый вектор в центрированном индексе центрируется тем же средним:
    сырой вектор иначе сравнивался бы с запросом по чужой шкале."""
    store = embeddings.VectorStore()
    mean = [0.1] * 512
    store.means = {"image": mean}
    raw = [1.0] + [0.0] * 511
    store.upsert({"id": "up-new"}, raw, "image")
    stored = store.vector_of("up-new", "image")
    assert stored == pytest.approx(embeddings.center_vector(raw, mean))
    assert stored != raw
    # вида со средним нет — вектор остаётся сырым (индекс ещё не центрирован)
    store.upsert({"id": "up-raw"}, raw, "text")
    assert store.vector_of("up-raw", "text") == raw


def test_add_centering_is_idempotent():
    """Повторный прогон индекса без --reset не вычитает среднее второй раз."""
    rng = np.random.default_rng(11)
    store = embeddings.VectorStore()
    store.items = [
        {"pin": {"id": f"up-{i}"}, "vector": rng.normal(0.5, 0.1, 512).tolist(), "kind": "image"}
        for i in range(3)
    ]
    embeddings.add_centering(store)
    centered = [it["vector"][:] for it in store.items]
    means = store.means["image"][:]
    embeddings.add_centering(store)
    assert store.means["image"] == means
    for before, item in zip(centered, store.items):
        assert item["vector"] == pytest.approx(before)


def test_update_pin_refreshes_snapshot_without_touching_vector():
    """Поиск по фото отдаёт карточку из индекса — снимок обязан обновляться
    после публикации, а вектор при этом не трогаем."""
    store = embeddings.VectorStore()
    store.items = [
        {
            "pin": {"id": "up-1", "status": "processing"},
            "vector": [0.1, 0.2],
            "kind": "image",
        }
    ]
    assert store.update_pin({"id": "up-1", "status": "published"}) is True
    assert store.items[0]["pin"]["status"] == "published"
    assert store.items[0]["vector"] == [0.1, 0.2]
    assert store.update_pin({"id": "up-missing"}) is False


def test_store_discards_foreign_model(tmp_path, monkeypatch):
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "vectors.json")
    # иначе load() уйдёт в настоящий shared/vectors.seed.json репозитория
    monkeypatch.setattr(embeddings, "SEED_PATH", tmp_path / "no-seed.json")
    (tmp_path / "vectors.json").write_text(
        json.dumps({"version": 3, "model": "cohere/embed-5-fast", "dim": 1024, "items": [1]}),
        encoding="utf-8",
    )
    store = embeddings.VectorStore()
    store.load()
    assert store.items == []


def _seed_file(tmp_path, items: list[dict]):
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps(
            {
                "version": embeddings.STORE_VERSION,
                "model": embeddings.embed_model(),
                "dim": embeddings.embed_dimensions(),
                "items": items,
            }
        ),
        encoding="utf-8",
    )
    return seed


def test_store_falls_back_to_seed(tmp_path, monkeypatch):
    """Свежая машина: локального кэша нет — берём сид из shared/."""
    monkeypatch.setattr(embeddings, "STORE_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(
        embeddings,
        "SEED_PATH",
        _seed_file(tmp_path, [{"pin": {"id": "ov-1"}, "vector": [0.0] * 512, "kind": "text"}]),
    )
    store = embeddings.VectorStore()
    store.load()
    assert len(store.items) == 1
    assert store.model == embeddings.embed_model()


def test_store_prefers_cache_and_ignores_empty_one(tmp_path, monkeypatch):
    """Непустой локальный кэш важнее сида; пустой — не прячет сид."""
    seed_items = [{"pin": {"id": "ov-1"}, "vector": [0.0] * 512, "kind": "text"}]
    monkeypatch.setattr(
        embeddings, "SEED_PATH", _seed_file(tmp_path, seed_items)
    )

    cache = tmp_path / "vectors.json"
    cache.write_text(
        json.dumps(
            {
                "version": embeddings.STORE_VERSION,
                "model": embeddings.embed_model(),
                "dim": embeddings.embed_dimensions(),
                "items": [{"pin": {"id": "up-1"}, "vector": [0.0] * 512, "kind": "text"}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(embeddings, "STORE_PATH", cache)
    store = embeddings.VectorStore()
    store.load()
    assert [it["pin"]["id"] for it in store.items] == ["up-1"]

    cache.write_text(
        json.dumps(
            {
                "version": embeddings.STORE_VERSION,
                "model": embeddings.embed_model(),
                "dim": embeddings.embed_dimensions(),
                "items": [],
            }
        ),
        encoding="utf-8",
    )
    store = embeddings.VectorStore()
    store.load()
    assert [it["pin"]["id"] for it in store.items] == ["ov-1"]


def test_backend_defaults_to_local():
    assert embeddings.embed_backend() == "local"
    assert embeddings.embed_model().startswith("local-ruclip-b32")
    assert embeddings.embed_dimensions() == 512


@needs_weights
def test_embeddings_api_contract(client):
    status = client.get("/api/embeddings/status")
    assert status.status_code == 200
    assert status.json()["backend"] == "local"
    assert status.json()["dimensions"] == 512

    response = client.post("/api/embeddings/text", json={"texts": ["торт", "кошка"]})
    assert response.status_code == 200
    body = response.json()
    assert body["dim"] == 512
    assert len(body["vectors"]) == 2
    assert len(body["vectors"][0]) == 512

    image = client.post(
        "/api/embeddings/image",
        files={"file": ("pin.png", _png(), "image/png")},
    )
    assert image.status_code == 200
    assert len(image.json()["vector"]) == 512


@needs_weights
def test_embeddings_api_rejects_broken_image(client):
    response = client.post(
        "/api/embeddings/image",
        files={"file": ("pin.png", b"<html>not a picture</html>", "image/png")},
    )
    assert response.status_code == 400
