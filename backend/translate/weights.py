# -*- coding: utf-8 -*-
"""Веса переводчика OPUS-MT-tiny (ru↔en) и проверка целостности.

Два направления — два отдельных репозитория (Marian односторонний по
конструкции, «слить в один граф» нельзя; см. docs/translate-plan.md):

* `Helsinki-NLP/opus-mt_tiny_rus-eng` — 25.4M параметров, Apache-2.0;
* `Helsinki-NLP/opus-mt_tiny_eng-rus` — зеркальный студент той же дистилляции.

В git попадает только то, что нужно рантайму: ONNX-графы + `tokenizer.json`
(быстрый токенизатор, читается библиотекой `tokenizers` без transformers и
без torch). `source.spm`/`vocab.json` и прочие исходники токенизатора в git
не нужны — они нужны только экспорту.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co"
# Что качаем у источника для экспорта (он же — «источник правды» токенизатора).
EXPORT_FILES = (
    "config.json",
    "generation_config.json",
    "source.spm",
    "target.spm",
    "vocab.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "added_tokens.json",
)

# Файлы рантайма. Имена фиксированы: encoder_model / decoder_model /
# decoder_with_past_model — как их называет optimum при экспорте.
RUNTIME_FILES = (
    "encoder_model.onnx",
    "decoder_model.onnx",
    "decoder_with_past_model.onnx",
    "source.spm",
    "target.spm",
    "vocab.json",
)

# Ожидаемые размеры int8-графов с допуском (int8 примерно вдвое меньше fp32).
EXPECTED_MB = {
    "encoder_model.onnx": (10, 60),
    "decoder_model.onnx": (10, 80),
    "decoder_with_past_model.onnx": (10, 80),
    "source.spm": (0.5, 2.0),
    "target.spm": (0.5, 2.0),
    "vocab.json": (0.5, 3.0),
}

DIRECTIONS = ("ru-en", "en-ru")

_REPO_BY_DIR = {
    "ru-en": "Helsinki-NLP/opus-mt_tiny_rus-eng",
    "en-ru": "Helsinki-NLP/opus-mt_tiny_eng-rus",
}


def models_dir(direction: str) -> Path:
    override = os.environ.get("TRANSLATE_MODELS_DIR")
    root = Path(override) if override else Path(__file__).resolve().parent.parent / "models" / "translate"
    return root / direction


def repo_of(direction: str) -> str:
    return _REPO_BY_DIR[direction]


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


def download_sources(direction: str, force: bool = False) -> Path:
    """Исходные файлы репозитория (нужны экспорту, не рантайму)."""
    folder = models_dir(direction)
    for name in EXPORT_FILES:
        dest = folder / name
        if dest.exists() and dest.stat().st_size > 0 and not force:
            continue
        _download(f"{BASE}/{repo_of(direction)}/resolve/main/{name}", dest)
    return folder


def graph_path(direction: str, graph: str) -> Path:
    """Файл графа: int8, если экспортирован, иначе fp32."""
    folder = models_dir(direction)
    int8 = folder / f"{graph}_int8.onnx"
    return int8 if int8.exists() else folder / f"{graph}.onnx"


def present(direction: str) -> bool:
    """Готовы ли ONNX-графы и токенизатор для направления."""
    folder = models_dir(direction)
    for graph in ("encoder_model", "decoder_model", "decoder_with_past_model"):
        path = graph_path(direction, graph)
        if not path.exists() or path.stat().st_size == 0:
            return False
        mb = path.stat().st_size / 1048576
        if not 5 <= mb <= 80:
            return False
    for name in ("source.spm", "target.spm", "vocab.json"):
        path = folder / name
        if not path.exists() or not 0.3 <= path.stat().st_size / 1048576 <= 3.0:
            return False
    return True


def config(direction: str) -> dict:
    with open(models_dir(direction) / "config.json", encoding="utf-8") as fh:
        return json.load(fh)


def generation_config(direction: str) -> dict:
    path = models_dir(direction) / "generation_config.json"
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    # Фоллбэк — значения Marian по умолчанию: старт = pad, eos = 0.
    return {"decoder_start_token_id": 32000, "eos_token_id": 0, "pad_token_id": 32000}


def status() -> dict:
    return {direction: present(direction) for direction in DIRECTIONS}


if __name__ == "__main__":
    force = "--force" in sys.argv
    for direction in DIRECTIONS:
        path = download_sources(direction, force=force)
        print(f"{direction}: исходники токенизатора и конфиги -> {path}")
