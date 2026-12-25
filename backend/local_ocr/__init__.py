# -*- coding: utf-8 -*-
"""Опциональный офлайн-OCR Pinly: TrOCR-small-printed (ViT + RoBERTa), без сети.

Единственное публичное место модуля:
* `enabled()` — лежат ли на месте веса (int8-ONNX-графы, tokenizer.json,
  конфиги). Нет весов — шаг OCR в конвейере пропускается;
* `status()` — диагностика (файлы, каталог, загружен ли рантайм);
* `read_text(image_bytes, max_length=48)` — распознать строку печатного
  текста на картинке; пустые/битые байты и отсутствие весов дают "".

Модель распознаёт одну строку печатного текста. Веса в git не входят:
экспорт разовый, см. `python -m backend.local_ocr.export_onnx` и docs/ocr.md.
"""

from __future__ import annotations

from . import weights
from .runtime import DEFAULT_MAX_LENGTH, instance

__all__ = ["enabled", "read_text", "status"]


def enabled() -> bool:
    """Готов ли OCR к работе (файлы модели на месте)."""
    return weights.present()


def status() -> dict:
    return instance().status()


def read_text(image_bytes: bytes, max_length: int = DEFAULT_MAX_LENGTH) -> str:
    """Текст с картинки или "" — при пустых/битых байтах и без весов."""
    if not image_bytes or not enabled():
        return ""
    return instance().read_text(image_bytes, max_length=max_length)
