# -*- coding: utf-8 -*-
"""Скачивание весов ruCLIP и проверка целостности.

int8-ONNX (≈150 МБ), bpe.model и config.json лежат в git — свежий clone
работает сразу. fp32 pytorch_model.bin (577 МБ) в git не входит: он нужен
только разовому экспорту ONNX (`python -m backend.local_embed.export_onnx`),
и ensure_weights() докачает его при необходимости.

Оба рантайма ищут файлы в MODELS_DIR, поэтому каталог можно подменить
переменной RUCLIP_MODELS_DIR (тесты, второй стенд).

Источник — Hugging Face. Качаем обычным urllib, а не huggingface_hub:
одна зависимость меньше, а версия хаба ломает старый API кэша.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

REPO = "ai-forever/ruclip-vit-base-patch32-224"
REPO_URL = f"https://huggingface.co/{REPO}/resolve/main"

# Имена файлов у источника — как в репозитории модели.
CONFIG = "config.json"
TOKENIZER = "bpe.model"
WEIGHTS = "pytorch_model.bin"

# Ожидаемые размеры: обрезанный файл должен отличаться, а не падать позже
# с «unexpected key». Проверяем с допуском, потому что байты у HF и LFS
# совпадают, но округление никто не гарантирует.
EXPECTED_BYTES = {
    CONFIG: (300, 2_000),
    TOKENIZER: (700_000, 800_000),
    WEIGHTS: (600_000_000, 620_000_000),
}


def models_dir() -> Path:
    override = os.environ.get("RUCLIP_MODELS_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "models" / "ruclip-b32"


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if sys.stderr.isatty() and total:
                pct = done * 100 // total
                sys.stderr.write(f"\r{dest.name}: {done >> 20} МБ / {total >> 20} МБ ({pct}%)")
                sys.stderr.flush()
    if sys.stderr.isatty():
        sys.stderr.write("\n")
    tmp.replace(dest)


def ensure_weights(force: bool = False) -> Path:
    """Скачать недостающие файлы модели. Возвращает каталог с весами."""
    folder = models_dir()
    for name, (low, high) in EXPECTED_BYTES.items():
        dest = folder / name
        if dest.exists() and not force:
            size = dest.stat().st_size
            if low <= size <= high:
                continue
            # Недокачанный файл — перекачиваем целиком.
            dest.unlink()
        _download(f"{REPO_URL}/{name}", dest)
        size = dest.stat().st_size
        if not low <= size <= high:
            raise RuntimeError(f"{name}: неожиданный размер {size} байт (ждали {low}..{high})")
    return folder


def config() -> dict:
    with open(models_dir() / CONFIG, encoding="utf-8") as fh:
        return json.load(fh)


def weights_present() -> bool:
    """Достаточно ли файлов, чтобы считать векторы.

    int8-ONNX в git, fp32-бин — нет, поэтому обе ветки равноправны:
    есть ONNX — работаем на onnxruntime без 600-МБ бина; нет ONNX, но
    есть fp32 — работаем на torch. Без обоих — векторный поиск выключен.
    """
    folder = models_dir()
    meta_ok = all(
        (folder / name).exists() and low <= (folder / name).stat().st_size <= high
        for name, (low, high) in ((CONFIG, EXPECTED_BYTES[CONFIG]), (TOKENIZER, EXPECTED_BYTES[TOKENIZER]))
    )
    if not meta_ok:
        return False
    onnx_ok = all((folder / name).exists() for name in ("vision_int8.onnx", "text_int8.onnx"))
    if onnx_ok:
        return True
    low, high = EXPECTED_BYTES[WEIGHTS]
    return (folder / WEIGHTS).exists() and low <= (folder / WEIGHTS).stat().st_size <= high


if __name__ == "__main__":
    path = ensure_weights(force="--force" in sys.argv)
    print(f"веса ruCLIP: {path}")
