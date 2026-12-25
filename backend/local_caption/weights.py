# -*- coding: utf-8 -*-
"""Веса локального генератора alt-подписей (BLIP image captioning) и их проверка.

Модель: `Salesforce/blip-image-captioning-base` (BSD-3-Clause, ~990 МБ fp32,
247M параметров). Рантайму нужны только ONNX-графы и `tokenizer.json` —
их готовит `python -m backend.local_caption.export_onnx`.

Веса в git не хранятся (слишком большие). Каталог по умолчанию —
`backend/models/caption`, переопределяется env `CAPTION_MODELS_DIR`.
Если файлов нет, модуль мягко выключается и alt собирается из тегов RAM++.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MODEL_REPO = "Salesforce/blip-image-captioning-base"
MODEL_LICENSE = "BSD-3-Clause"
TOKENIZER_FILE = "tokenizer.json"
CONFIG_FILE = "config.json"

# Допустимые наборы графов: либо один общий `model.onnx`, либо
# раздельные vision_model.onnx + decoder_model.onnx (как экспортирует optimum).
SPLIT_GRAPHS = ("vision_model.onnx", "decoder_model.onnx")
SINGLE_GRAPH = "model.onnx"

# Минимальные размеры, чтобы не принять недокачанный файл за рабочий.
MIN_GRAPH_MB = 1.0
MIN_TOKENIZER_BYTES = 100

_EXPORT_FILES = (
    "config.json",
    "generation_config.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.txt",
    "tokenizer.json",
)


def models_dir() -> Path:
    override = os.environ.get("CAPTION_MODELS_DIR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "models" / "caption"


def _graph_ok(path: Path) -> bool:
    return path.exists() and path.stat().st_size >= MIN_GRAPH_MB * 1048576


def graphs(folder: Path | None = None) -> dict[str, bool]:
    """Какие графы на месте: {'model.onnx': bool, 'vision_model.onnx': bool, ...}."""
    folder = folder or models_dir()
    names = (SINGLE_GRAPH,) + SPLIT_GRAPHS
    return {name: _graph_ok(folder / name) for name in names}


def has_graphs(folder: Path | None = None) -> bool:
    present = graphs(folder)
    return present[SINGLE_GRAPH] or (present["vision_model.onnx"] and present["decoder_model.onnx"])


def tokenizer_present(folder: Path | None = None) -> bool:
    folder = folder or models_dir()
    path = folder / TOKENIZER_FILE
    return path.exists() and path.stat().st_size >= MIN_TOKENIZER_BYTES


def weights_present(folder: Path | None = None) -> bool:
    """Готов ли каталог к инференсу: графы + быстрый токенизатор."""
    return has_graphs(folder) and tokenizer_present(folder)


def config(folder: Path | None = None) -> dict:
    folder = folder or models_dir()
    path = folder / CONFIG_FILE
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def status(folder: Path | None = None) -> dict:
    folder = folder or models_dir()
    return {
        "enabled": weights_present(folder),
        "model": MODEL_REPO,
        "license": MODEL_LICENSE,
        "folder": str(folder),
        "tokenizer": tokenizer_present(folder),
        "graphs": graphs(folder),
    }


if __name__ == "__main__":
    print(json.dumps(status(), ensure_ascii=False, indent=2))
    sys.exit(0)
