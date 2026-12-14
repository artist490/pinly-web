# -*- coding: utf-8 -*-
"""Локальная NSFW-модерация картинок пинов (int8-ONNX, onnxruntime, CPU).

Замена удалённого `nemotron-3.5-super-vl:free` (crowllm.com) для сигнала
offensive/NSFW: классификатор `unitary/unbiased-nsfw-classifier`, экспорт в
int8-ONNX (~85–110 МБ, бюджет 100–300 МБ), Apache-2.0 — коммерция разрешена.

Единственное место, где живёт «включена ли локальная модерация»:
* `enabled()` — есть ли веса (config + preprocessor_config + moderation_int8.onnx);
* `classify_image_bytes(bytes)` → {"sfw": p, "nsfw": p} или None, когда выключено;
* `status()` — диагностика для healthcheck/админки.

Работает офлайн и без ключа CROWLLM_API_KEY. Не критична: если весов нет или
инференс упал, `autoreview.py` молча идёт прежним путём (nemotron, если ключ
есть) — публикация не падает. Текст пина классификатор не читает (это
бинарный image-классификатор): spam/copyright остаются на nemotron.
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
