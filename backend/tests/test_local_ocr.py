# -*- coding: utf-8 -*-
"""Тесты офлайн-OCR (backend/local_ocr).

Веса TrOCR в git не входят, поэтому основной контур проверяет штатное
выключение, препроцессинг и логику жадной генерации на фейковых сессиях.
Реальный инференс — только если веса экспортированы (`OCR_MODELS_DIR` или
`backend/models/ocr`), иначе тесты пропускаются.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pytest

from backend import local_ocr
from backend.local_ocr import runtime, weights
from backend.local_ocr.runtime import OcrReader, open_image, preprocess_image

needs_weights = pytest.mark.skipif(
    not local_ocr.enabled(), reason="нет весов TrOCR в backend/models/ocr (или OCR_MODELS_DIR)"
)


@pytest.fixture(autouse=True)
def _reset_reader(monkeypatch):
    """Синглтон рантайма не должен переживать подмену OCR_MODELS_DIR."""
    monkeypatch.setattr(runtime, "_instance", None)
    yield


def _text_png(text: str = "Hello 123", size=(420, 96)) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, (255, 255, 255))
    ImageDraw.Draw(image).text((16, 28), text, fill=(0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _image_png(color=(120, 120, 120), size=(64, 64)) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


# --- штатное выключение без весов -----------------------------------------


def test_disabled_on_empty_models_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_MODELS_DIR", str(tmp_path))
    assert weights.models_dir() == tmp_path
    assert weights.present() is False
    assert local_ocr.enabled() is False
    info = local_ocr.status()
    assert info["enabled"] is False
    assert set(info["files"]) >= {"encoder_model", "decoder_model", "tokenizer.json"}
    assert not any(info["files"].values())


def test_models_dir_default(monkeypatch):
    monkeypatch.delenv("OCR_MODELS_DIR", raising=False)
    folder = weights.models_dir()
    assert folder.parts[-2:] == ("models", "ocr")


def test_read_text_empty_and_garbage_without_weights(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_MODELS_DIR", str(tmp_path))
    assert local_ocr.read_text(b"") == ""
    assert local_ocr.read_text(b"not an image at all") == ""
    assert local_ocr.read_text(_image_png()) == ""


def test_weights_status_requires_all_files(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_MODELS_DIR", str(tmp_path))
    # Обрезанный «граф» не должен считаться готовым.
    (tmp_path / "encoder_model_int8.onnx").write_bytes(b"0" * 100)
    (tmp_path / "decoder_model_int8.onnx").write_bytes(b"0" * 100)
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    assert weights.present() is False
    assert local_ocr.enabled() is False


# --- препроцессинг --------------------------------------------------------


def test_preprocess_shape_and_range():
    image = open_image(_text_png())
    options = weights.preprocessor_config() if weights.models_dir().exists() else {
        "size": weights.DEFAULT_IMAGE_SIZE,
        "image_mean": list(weights.DEFAULT_MEAN),
        "image_std": list(weights.DEFAULT_STD),
        "resample": 3,
    }
    size = min(int(options["size"]), 64)  # на тест хватит меньшего размера
    array = preprocess_image(
        image,
        size=size,
        mean=options["image_mean"],
        std=options["image_std"],
        resample=options["resample"],
    )
    assert array.shape == (1, 3, size, size)
    assert array.dtype == np.float32
    assert np.isfinite(array).all()
    # Нормализация DeiT (mean=std=0.5): пиксели 0..255 → примерно [-1, 1].
    assert float(array.min()) >= -1.05
    assert float(array.max()) <= 1.05
    # Картинка с текстом не плоская: есть и белый фон, и тёмные буквы.
    assert float(array.max() - array.min()) > 0.5


def test_preprocess_converts_palette_to_rgb():
    from PIL import Image

    image = Image.new("P", (32, 32), 5)
    array = preprocess_image(image, size=16, mean=[0.5, 0.5, 0.5], std=[0.5, 0.5, 0.5])
    assert array.shape == (1, 3, 16, 16)
    assert array.dtype == np.float32


# --- генерация на фейковых ONNX-сессиях -----------------------------------


class _FakeSession:
    def __init__(self, inputs, outputs, run):
        self._inputs = [SimpleNamespace(name=name) for name in inputs]
        self._outputs = [SimpleNamespace(name=name) for name in outputs]
        self._run = run
        self.calls = 0

    def get_inputs(self):
        return self._inputs

    def get_outputs(self):
        return self._outputs

    def run(self, _outputs, feed):
        self.calls += 1
        return self._run(feed)


def _fake_reader(tmp_path, monkeypatch, plan, vocab_size=32):
    """Читатель с фейковыми графами: план токенов → в logits через argmax."""
    reader = OcrReader(tmp_path)
    monkeypatch.setattr(weights, "present", lambda: True)

    encoder = _FakeSession(
        ["pixel_values"],
        ["last_hidden_state"],
        lambda feed: [np.zeros((1, 4, 8), dtype=np.float32)],
    )

    def decoder_run(feed):
        ids = feed["decoder_input_ids"][0]
        step = len(ids) - 1
        target = plan[step] if step < len(plan) else 2
        logits = np.zeros((1, len(ids), vocab_size), dtype=np.float32)
        logits[0, -1, target] = 10.0
        return [logits]

    decoder = _FakeSession(
        ["decoder_input_ids", "encoder_hidden_states", "encoder_attention_mask"],
        ["logits"],
        decoder_run,
    )

    def session(name, enc=encoder, dec=decoder):
        if name == "encoder_model":
            return enc
        if name == "decoder_model":
            return dec
        raise AssertionError(f"неожиданный граф {name}")

    monkeypatch.setattr(reader, "_session", session)
    monkeypatch.setattr(
        reader,
        "_tokenizer_obj",
        lambda: SimpleNamespace(decode=lambda ids: " ".join(f"t{i}" for i in ids)),
    )
    monkeypatch.setattr(
        reader,
        "_specials_config",
        lambda: {"decoder_start_token_id": 2, "eos_token_id": 2, "pad_token_id": 1, "bos_token_id": 0},
    )
    monkeypatch.setattr(
        reader,
        "_preprocess_options",
        lambda: {"size": 16, "image_mean": [0.5, 0.5, 0.5], "image_std": [0.5, 0.5, 0.5], "resample": 3},
    )
    return reader, encoder, decoder


def test_generation_stops_on_eos(tmp_path, monkeypatch):
    reader, encoder, decoder = _fake_reader(tmp_path, monkeypatch, [10, 11, 2])
    text = reader.read_text(_image_png(), max_length=16)
    assert text == "t10 t11"
    assert encoder.calls == 1
    # первый вызов с [2], затем [2,10], [2,10,11]
    assert decoder.calls == 3


def test_generation_respects_max_length(tmp_path, monkeypatch):
    reader, _encoder, decoder = _fake_reader(tmp_path, monkeypatch, [10] * 20)
    text = reader.read_text(_image_png(), max_length=3)
    assert text == "t10 t10 t10"
    assert decoder.calls == 3


def test_inference_exception_propagates(tmp_path, monkeypatch):
    reader = OcrReader(tmp_path)
    monkeypatch.setattr(weights, "present", lambda: True)
    monkeypatch.setattr(
        reader,
        "_preprocess_options",
        lambda: {"size": 16, "image_mean": [0.5, 0.5, 0.5], "image_std": [0.5, 0.5, 0.5], "resample": 3},
    )

    def boom(_name):
        raise RuntimeError("onnxruntime упал")

    monkeypatch.setattr(reader, "_session", boom)
    with pytest.raises(RuntimeError, match="onnxruntime"):
        reader.read_text(_image_png())


def test_broken_bytes_returns_empty_even_with_weights(tmp_path, monkeypatch):
    reader = OcrReader(tmp_path)
    monkeypatch.setattr(weights, "present", lambda: True)
    assert reader.read_text(b"") == ""
    assert reader.read_text(b"<html>not an image</html>") == ""


# --- реальный инференс (только при наличии весов) -------------------------


@needs_weights
def test_read_text_recognizes_synthetic_line():
    text = local_ocr.read_text(_text_png("Hello 123"))
    assert "hello" in text.lower()


@needs_weights
def test_read_text_is_deterministic():
    png = _text_png("Pinly")
    assert local_ocr.read_text(png) == local_ocr.read_text(png)
