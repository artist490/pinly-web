# -*- coding: utf-8 -*-
"""Локальный переводчик ru↔en: две модели OPUS-MT-tiny, без ключей и сети.

Единственное место, где живёт «включён ли переводчик»:
* `enabled()` — на месте ли ONNX-графы и токенизаторы обоих направлений;
* `translate(text, target)` — перевод, направление по письменности текста;
* `roundtrip(text)` — перевод туда-обратно + косинус с оригиналом по ruCLIP:
  мера надёжности перевода, а не его «улучшение» (итерации круга только
  теряют детали).

Зачем он сайту: внешние источники (Openverse, Wikimedia, Cleveland, Met) —
англоязычные API, русский запрос уходит туда как есть и почти всегда даёт
пусто. Перевод запроса перед походом наружу — самый дешёвый способ поднять
качество внешней выдачи. Модели — дистилляты OPUS-MT по 25.4M параметров
(Apache-2.0), int8-ONNX, CPU.
"""

from __future__ import annotations

from . import weights
from .runtime import instance

__all__ = ["enabled", "instance", "roundtrip", "status", "translate", "weights"]


def enabled() -> bool:
    return all(weights.status().values())


def status() -> dict:
    return instance().status()


def translate(text: str, target: str | None = None) -> str:
    return instance().translate(text, target)


def roundtrip(text: str) -> tuple[str, float]:
    return instance().roundtrip(text)
