# -*- coding: utf-8 -*-
"""Тесты локальных alt-подписей (backend/local_caption).

Веса BLIP в git не лежат, поэтому основной путь (теги RAM++ + локализация)
проверяется без сети и моделей, а ONNX-рантайм — на моках/фейковых сессиях.
"""

import io
import sys
import types

import backend

import numpy as np
import pytest
from PIL import Image

from backend import local_caption
from backend.local_caption import weights
from backend.local_caption.runtime import CaptionModel, preprocess_bytes


def _png(size=(64, 48), color=(120, 160, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def _fake_russian(tags):
    table = {
        "coffee": "кофе",
        "table": "стол",
        "sky": "небо",
        "cat": "кошка",
    }
    return [table.get(t.casefold(), t) for t in tags]


# --- alt_from_tags --------------------------------------------------------


def test_alt_from_tags_builds_russian_phrase(monkeypatch):
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)
    alt = local_caption.alt_from_tags(["coffee", "table", "sky"])
    assert alt == "Изображение: кофе, стол, небо."
    assert alt.endswith(".")


def test_alt_from_tags_single_tag():
    alt = local_caption.alt_from_tags(["coffee"])
    assert alt.startswith("Изображение: ")
    assert "coffee" in alt.casefold() or "кофе" in alt.casefold()
    assert alt.endswith(".")


def test_alt_from_tags_empty_and_garbage():
    assert local_caption.alt_from_tags([]) == ""
    assert local_caption.alt_from_tags(None) == ""
    assert local_caption.alt_from_tags(["", "   ", "!!!", "123", "_-_"]) == ""
    assert local_caption.alt_from_tags([None, 42, b"   "]) == ""


def test_alt_from_tags_cleans_duplicates_and_spaces(monkeypatch):
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)
    alt = local_caption.alt_from_tags(
        [" coffee ", "Coffee", "coffee", "  table  ", "TABLE", "ice_cream", "sky"]
    )
    assert alt == "Изображение: кофе, стол, ice cream, небо."
    # дублей нет
    assert alt.count("кофе") == 1
    assert alt.count("стол") == 1


def test_alt_from_tags_limits_tag_count(monkeypatch):
    monkeypatch.setattr(local_caption, "_localize_tags", lambda tags: list(tags))
    tags = [f"tag{i}" for i in range(12)]
    alt = local_caption.alt_from_tags(tags)
    assert alt.startswith("Изображение: ")
    assert "tag0" in alt and "tag4" in alt
    assert "tag5" not in alt
    assert alt.count(",") == 4  # 5 тегов → 4 запятые


def test_alt_from_tags_limits_length():
    long_tags = ["a" * 80 for _ in range(5)]
    alt = local_caption.alt_from_tags(long_tags)
    assert alt
    assert len(alt) <= local_caption.MAX_ALT_LEN
    assert alt.startswith("Изображение: ")
    assert alt.endswith(".") or alt.endswith("…") or alt.endswith("….")


def test_alt_from_tags_falls_back_to_english_without_translations(monkeypatch):
    # имитируем отсутствие backend.tag_translations
    monkeypatch.delattr(backend, "tag_translations", raising=False)
    monkeypatch.setitem(sys.modules, "backend.tag_translations", None)
    alt = local_caption.alt_from_tags(["coffee", "table"])
    assert alt == "Изображение: coffee, table."


def test_alt_from_tags_uses_tag_translations_module(monkeypatch):
    """Если модуль локализации на месте, alt русский (иначе — английский фолбэк)."""
    fake = types.ModuleType("backend.tag_translations")
    fake.localize_tag = lambda tag: {"coffee": "кофе"}.get(tag.casefold(), tag)
    fake.localize_tags = lambda tags: [
        {"coffee": "кофе", "table": "стол"}.get(t.casefold(), t) for t in tags
    ]
    monkeypatch.setitem(sys.modules, "backend.tag_translations", fake)
    monkeypatch.setattr(backend, "tag_translations", fake, raising=False)
    alt = local_caption.alt_from_tags(["coffee", "table"])
    assert alt == "Изображение: кофе, стол."


def test_alt_from_tags_localize_adapter_handles_localize_tag_only(monkeypatch):
    tags = ["coffee", "sky"]
    fake = types.ModuleType("backend.tag_translations")
    fake.localize_tag = lambda tag: {"coffee": "кофе", "sky": "небо"}.get(tag, tag)
    monkeypatch.setitem(sys.modules, "backend.tag_translations", fake)
    monkeypatch.setattr(backend, "tag_translations", fake, raising=False)
    assert local_caption._localize_tags(tags) == ["кофе", "небо"]


def test_alt_from_tags_localize_adapter_handles_module_error(monkeypatch):
    fake = types.ModuleType("backend.tag_translations")
    fake.localize_tag = lambda tag: (_ for _ in ()).throw(RuntimeError("boom"))
    monkeypatch.setitem(sys.modules, "backend.tag_translations", fake)
    monkeypatch.setattr(backend, "tag_translations", fake, raising=False)
    assert local_caption._localize_tags(["coffee"]) == ["coffee"]


# --- status и disabled-режим ---------------------------------------------


def test_status_on_empty_models_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CAPTION_MODELS_DIR", str(tmp_path / "caption-empty"))
    assert weights.models_dir() == tmp_path / "caption-empty"
    assert local_caption.enabled() is False
    info = local_caption.status()
    assert info["enabled"] is False
    assert info["model"] == "Salesforce/blip-image-captioning-base"
    assert info["license"] == "BSD-3-Clause"
    assert info["folder"] == str(tmp_path / "caption-empty")
    assert info["tokenizer"] is False
    assert info["graphs"]["model.onnx"] is False
    assert info["runtime"] is None
    assert info["loaded"] is False
    assert info["fallback"] == "alt_from_tags"


def test_disabled_model_returns_empty_caption(tmp_path, monkeypatch):
    monkeypatch.setenv("CAPTION_MODELS_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr(local_caption, "enabled", lambda: False)
    assert local_caption.caption_image(_png()) == ""
    assert local_caption.generate_alt(_png()) == ""
    assert local_caption.generate_alt(_png(), []) == ""


# --- generate_alt ---------------------------------------------------------


def test_generate_alt_disabled_falls_back_to_tags(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: False)
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)
    alt = local_caption.generate_alt(_png(), ["coffee", "table"])
    assert alt == "Изображение: кофе, стол."


def test_generate_alt_uses_mocked_model_caption(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: True)
    monkeypatch.setattr(local_caption, "caption_image", lambda data: "a cat on a sofa")
    alt = local_caption.generate_alt(_png(), ["coffee"])
    assert alt == "a cat on a sofa"


def test_generate_alt_model_error_falls_back_to_tags(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: True)
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)

    def boom(_data):
        raise RuntimeError("onnx упал")

    monkeypatch.setattr(local_caption, "caption_image", boom)
    alt = local_caption.generate_alt(_png(), ["sky"])
    assert alt == "Изображение: небо."


def test_generate_alt_empty_model_caption_falls_back_to_tags(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: True)
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)
    monkeypatch.setattr(local_caption, "caption_image", lambda _data: "")
    alt = local_caption.generate_alt(_png(), ["cat"])
    assert alt == "Изображение: кошка."


def test_generate_alt_without_image_uses_tags(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: True)
    monkeypatch.setattr(local_caption, "_localize_tags", _fake_russian)
    called = []
    monkeypatch.setattr(
        local_caption, "caption_image", lambda data: called.append(data) or "caption"
    )
    alt = local_caption.generate_alt(None, ["coffee"])
    assert alt == "Изображение: кофе."
    assert called == []


def test_generate_alt_empty_inputs_return_empty(monkeypatch):
    monkeypatch.setattr(local_caption, "enabled", lambda: False)
    assert local_caption.generate_alt() == ""
    assert local_caption.generate_alt(None, []) == ""
    assert local_caption.generate_alt(b"", ["", "  "]) == ""


# --- препроцессинг и ONNX-рантайм на фейках -------------------------------


def test_preprocess_bytes_shape_and_normalisation():
    tensor = preprocess_bytes(_png((400, 300), (200, 30, 40)))
    assert tensor.shape == (1, 3, 384, 384)
    assert tensor.dtype == np.float32
    red, green, blue = (tensor[0, i].mean() for i in range(3))
    assert red > green and red > blue


def test_preprocess_rejects_garbage():
    with pytest.raises(Exception):
        preprocess_bytes(b"not an image")


class _FakeInput:
    def __init__(self, name: str):
        self.name = name


class _FakeVision:
    def __init__(self):
        self.calls = 0

    def get_inputs(self):
        return [_FakeInput("pixel_values")]

    def run(self, _outputs, feed):
        assert "pixel_values" in feed
        self.calls += 1
        return [np.zeros((1, 5, 8), dtype=np.float32)]


class _FakeDecoder:
    def __init__(self, eos_id: int):
        self.eos_id = eos_id
        self.steps = []

    def get_inputs(self):
        return [_FakeInput("input_ids"), _FakeInput("encoder_hidden_states")]

    def run(self, _outputs, feed):
        seq = feed["input_ids"][0].tolist()
        self.steps.append(seq)
        assert feed["encoder_hidden_states"].shape == (1, 5, 8)
        # предсказываем токены 7, 8, eos
        next_id = {1: 7, 7: 8, 8: self.eos_id}.get(seq[-1], self.eos_id)
        logits = np.full((1, len(seq), 16), -1e9, dtype=np.float32)
        logits[0, -1, next_id] = 0.0
        return [logits]


class _FakeTokenizer:
    def decode(self, ids, skip_special_tokens=True):
        assert skip_special_tokens is True
        return "a  cat on a sofa" if ids == [7, 8] else ""


def test_runtime_greedy_decoding_with_fake_sessions(tmp_path):
    model = CaptionModel(tmp_path)
    model.eos_id = 9
    model.decoder_start_id = 1
    model.max_new_tokens = 10
    vision = _FakeVision()
    decoder = _FakeDecoder(eos_id=9)
    model._sessions = {"vision_model.onnx": vision, "decoder_model.onnx": decoder}
    model._tokenizer = _FakeTokenizer()

    text = model.caption(_png())
    assert text == "a cat on a sofa"
    assert vision.calls == 1
    # старт → 7 → 8 → eos: три шага декодера
    assert len(decoder.steps) == 3
    assert decoder.steps[0] == [1]
    assert decoder.steps[-1] == [1, 7, 8]


def test_runtime_caption_returns_empty_for_broken_image(tmp_path):
    model = CaptionModel(tmp_path)
    assert model.caption(b"definitely not an image") == ""
    assert model.caption(b"") == ""


def test_enabled_false_for_tiny_fake_files(tmp_path, monkeypatch):
    """Недокачанные/пустые файлы не должны включать модель."""
    folder = tmp_path / "caption"
    folder.mkdir()
    (folder / "model.onnx").write_bytes(b"x" * 100)
    (folder / "tokenizer.json").write_bytes(b"{}")
    monkeypatch.setenv("CAPTION_MODELS_DIR", str(folder))
    assert weights.weights_present() is False
    assert local_caption.enabled() is False
