# -*- coding: utf-8 -*-
"""Локальная NSFW-модерация картинок пинов (int8-ONNX, onnxruntime, CPU).

Замена удалённого `nemotron-3.5-super-vl:free` (crowllm.com) для сигнала
offensive/NSFW: классификатор `unitary/unbiased-nsfw-classifier`, экспорт в
int8-ONNX (~85–110 МБ, бюджет 100–300 МБ), Apache-2.0 — коммерция разрешена.

Единственное место, где живёт «включена ли локальная модерация»:
* `enabled()` — есть ли веса (config + preprocessor_config + moderation_int8.onnx);
* `classify_image_bytes(bytes)` → {"sfw": p, "nsfw": p} или None, когда выключено;
* `status()` — диагностика для healthcheck/админки.

Работает офлайн, внешних вызовов нет. Единственная цензура в цепочке
публикации: если весов нет — шаг пропускается, если инференс упал — пин
уходит в failed с кнопкой повтора (processing.py). Текст пина классификатор
не читает (бинарный image-классификатор): спам и копирайт ловит только
постпубликационная модерация по жалобам.
"""

from __future__ import annotations

from . import weights
from .runtime import LocalModerator, classify_image_bytes, enabled, status, warmup

__all__ = [
    "LocalModerator",
    "classify_image_bytes",
    "enabled",
    "status",
    "warmup",
    "weights",
]
