# -*- coding: utf-8 -*-
"""Веса офлайн-OCR (microsoft/trocr-small-printed) и проверка целостности.

Модель — VisionEncoderDecoder: ViT-энкодер (DeiT-small, 384×384) и
RoBERTa-декодер (d_model 256, vocab 64k). Распознаёт ОДНУ строку печатного
текста. Веса в git не входят: репозиторий не должен тяжелеть на десятки
мегабайт ради опционального шага. Пока файлов нет, `present()` возвращает
False, модуль мягко выключен, а конвейер пропускает шаг OCR.

Рантайму нужны только int8-ONNX-графы, `tokenizer.json` (быстрый RoBERTa
BPE, читается `tokenizers` без transformers и torch) и конфиги. Исходники
для экспорта (`sentencepiece.bpe.model`, `tokenizer_config.json` и т.д.)
качаются отдельно и рантайму не нужны.

Каталог весов: `backend/models/ocr`, перекрывается переменной OCR_MODELS_DIR.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co"
REPO = "microsoft/trocr-small-printed"

# Что качаем у источника для экспорта (не рантайм).
EXPORT_FILES = (
    "config.json",
    "generation_config.json",
    "preprocessor_config.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
)

# Графы, которые экспортирует optimum (без суффикса _int8 — имя базы).
GRAPHS = ("encoder_model", "decoder_model", "decoder_with_past_model")

# Файлы рантайма. Графы проверяются через graph_path (int8 или fp32).
RUNTIME_FILES = (
    "tokenizer.json",
    "config.json",
    "preprocessor_config.json",
)

# Минимальные размеры: обрезанный файл должен отличаться здесь, а не падать
# позже с «unexpected key» внутри onnxruntime. Верхнюю границу не зажимаем:
# fp32-графы в разы больше int8, и оба варианта допустимы.
MIN_BYTES = {
    "encoder_model": 1_000_000,
    "decoder_model": 1_000_000,
    "tokenizer.json": 10_000,
    "config.json": 100,
    "preprocessor_config.json": 20,
}

# Фоллбэки, если preprocessor_config.json отсутствует или без полей.
DEFAULT_IMAGE_SIZE = 384
DEFAULT_MEAN = (0.5, 0.5, 0.5)
DEFAULT_STD = (0.5, 0.5, 0.5)

# Фоллбэк generation_config: значения из config.json decoder у
# microsoft/trocr-small-printed (bos=0, pad=1, eos=decoder_start=2).
DEFAULT_GENERATION = {
    "bos_token_id": 0,
    "pad_token_id": 1,
    "eos_token_id": 2,
    "decoder_start_token_id": 2,
}


def models_dir() -> Path:
    override = os.environ.get("OCR_MODELS_DIR")
    if override and override.strip():
        return Path(override)
    return Path(__file__).resolve().parent.parent / "models" / "ocr"


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)


def download_sources(force: bool = False) -> Path:
    """Исходные файлы репозитория модели (нужны экспорту, не рантайму)."""
    folder = models_dir()
    for name in EXPORT_FILES:
        dest = folder / name
        if dest.exists() and dest.stat().st_size > 0 and not force:
            continue
        _download(f"{BASE}/{REPO}/resolve/main/{name}", dest)
    return folder


def graph_path(graph: str) -> Path:
    """Файл графа: int8, если экспортирован, иначе fp32."""
    folder = models_dir()
    int8 = folder / f"{graph}_int8.onnx"
    return int8 if int8.exists() else folder / f"{graph}.onnx"


def _file_ok(path: Path, min_bytes: int) -> bool:
    return path.exists() and path.is_file() and path.stat().st_size >= min_bytes


def status() -> dict:
    """Какие файлы рантайма на месте. Ключи — имена, значения — bool."""
    folder = models_dir()
    result = {
        graph: _file_ok(graph_path(graph), MIN_BYTES[graph]) for graph in ("encoder_model", "decoder_model")
    }
    for name in RUNTIME_FILES:
        result[name] = _file_ok(folder / name, MIN_BYTES[name])
    return result


def present() -> bool:
    """Готов ли OCR к работе: графы, токенизатор и оба конфига на месте."""
    return all(status().values())


def config() -> dict:
    with open(models_dir() / "config.json", encoding="utf-8") as fh:
        return json.load(fh)


def generation_config() -> dict:
    """Спецтокены генерации: generation_config.json, иначе из config.json."""
    path = models_dir() / "generation_config.json"
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            merged = dict(DEFAULT_GENERATION)
            merged.update({k: loaded[k] for k in DEFAULT_GENERATION if k in loaded})
            return merged
    decoder = {}
    cfg_path = models_dir() / "config.json"
    if cfg_path.exists():
        try:
            decoder = config().get("decoder", {}) or {}
        except (OSError, ValueError):
            decoder = {}
    merged = dict(DEFAULT_GENERATION)
    for key in DEFAULT_GENERATION:
        if key in decoder and decoder[key] is not None:
            merged[key] = int(decoder[key])
    return merged


def preprocessor_config() -> dict:
    """Размер входа, mean и std. Если файла нет — значения DeiT/TrOCR."""
    path = models_dir() / "preprocessor_config.json"
    loaded: dict = {}
    if path.exists():
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                loaded = data
        except (OSError, ValueError):
            loaded = {}

    size = loaded.get("size", DEFAULT_IMAGE_SIZE)
    if isinstance(size, dict):
        size = size.get("height") or size.get("shortest_edge") or DEFAULT_IMAGE_SIZE
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = DEFAULT_IMAGE_SIZE

    mean = loaded.get("image_mean") or DEFAULT_MEAN
    std = loaded.get("image_std") or DEFAULT_STD
    resample = loaded.get("resample", 3)
    return {
        "size": size if size > 0 else DEFAULT_IMAGE_SIZE,
        "image_mean": [float(v) for v in mean],
        "image_std": [float(v) for v in std],
        "resample": resample,
    }


if __name__ == "__main__":
    path = download_sources(force="--force" in sys.argv)
    print(f"исходники TrOCR: {path}")
