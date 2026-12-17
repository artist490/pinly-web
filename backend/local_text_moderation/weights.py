# -*- coding: utf-8 -*-
"""Веса локальной текстовой модерации: три ONNX-модели, CPU, офлайн.

Каталоги в `backend/models/text-moderation/`:

* `toxicity/` — `cointegrated/rubert-tiny-toxicity` (MIT), int8-ONNX 11.9 МБ:
  мультиметки non-toxic / insult / obscenity / threat / dangerous;
* `spam/` — `chuykovma/russian-spam-classifier-ru-onnx` (лицензия upstream не
  указана), int8-ONNX 29.4 МБ: rubert-tiny2, бинарный ham/spam;
* `url/` — `CrabInHoney/urlbert-tiny-v6` + голова `ealvaradob_phishing_dataset`
  (Apache-2.0), наш ONNX-экспорт 9.9 МБ: фишинг по строке URL.

Веса лежат в git (как ruCLIP и NSFW-классификатор): свежий clone работает
сразу, без скачивания. Проверяем и размер файлов: обрезанный файл должен
отличаться здесь, а не падать позже непонятной ошибкой.

Каталог можно подменить переменной TEXT_MODERATION_MODELS_DIR (тесты, второй
стенд). Нет файлов модели — соответствующая проверка мягко выключена.
"""

from __future__ import annotations

import os
from pathlib import Path

# Файлы модели и допустимый размер в байтах. Допуск широкий: байты в git
# и при копировании совпадают, но округление никто не гарантирует.
MODELS: dict[str, dict[str, tuple[int, int]]] = {
    "toxicity": {
        "model.onnx": (11_000_000, 13_000_000),
        "tokenizer.json": (600_000, 900_000),
        "config.json": (100, 5_000),
    },
    "spam": {
        "model.onnx": (27_000_000, 32_000_000),
        "tokenizer.json": (2_000_000, 3_000_000),
        "config.json": (100, 5_000),
    },
    "url": {
        "model.onnx": (8_500_000, 11_000_000),
        "tokenizer.json": (450_000, 650_000),
        "config.json": (100, 5_000),
    },
}


def models_dir() -> Path:
    override = os.environ.get("TEXT_MODERATION_MODELS_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "models" / "text-moderation"


def model_dir(name: str) -> Path:
    return models_dir() / name


def model_present(name: str) -> bool:
    """Все файлы модели на месте и не обрезаны."""
    folder = model_dir(name)
    for filename, (low, high) in MODELS[name].items():
        path = folder / filename
        if not path.exists():
            return False
        size = path.stat().st_size
        if not low <= size <= high:
            return False
    return True


def present() -> dict[str, bool]:
    """Какие модели доступны: {kind: bool}."""
    return {name: model_present(name) for name in MODELS}


def weights_present() -> bool:
    """Есть хотя бы одна модель — модерация текста включена (частично)."""
    return any(model_present(name) for name in MODELS)
