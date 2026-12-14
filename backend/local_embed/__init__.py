# -*- coding: utf-8 -*-
"""Локальные эмбеддинги Pinly: ruCLIP ViT-B/32-224 вместо платного шлюза.

Единственное место, где живёт «какая модель сейчас»:
* `enabled()` — есть ли веса (то есть можно ли вообще считать векторы);
* `model_name()` и `dim()` — то, что попадает в хранилище векторов;
* `embed_texts` / `embed_images` — синхронные функции для джоб и роутеров.

Асинхронная обёртка — в backend/embeddings.py: там же выбор бэкенда
(local | routerai) и кэш батчей.
"""

from __future__ import annotations

import threading

from . import weights

_encoder = None
_encoder_lock = threading.Lock()


def enabled() -> bool:
    """Веса на месте. Без них векторный поиск мягко выключается."""
    return weights.weights_present()


def encoder():
    """Синглтон энкодера. Грузится при первом обращении, не при импорте."""
    global _encoder
    if _encoder is None:
        with _encoder_lock:
            if _encoder is None:
                _encoder = _encoder_class()()
    return _encoder


def _encoder_class():
    # Модуль называется runtime, а не encoder: атрибут пакета `local_embed.encoder`
    # занят функцией-геттером, и одноимённый подмодуль молча подменил бы её.
    from .runtime import LocalEncoder

    return LocalEncoder


def model_name() -> str:
    """Имя модели для хранилища векторов. Рантайм входит в имя: int8 и fp32
    дают разные числа и не должны смешиваться в одном индексе."""
    folder = weights.models_dir()
    onnx = all((folder / name).exists() for name in ("vision_int8.onnx", "text_int8.onnx"))
    return f"local-ruclip-b32-{'int8' if onnx else 'fp32'}"


def dim() -> int:
    return 512


def status() -> dict:
    """Диагностика для /api/admin/embeddings и healthcheck."""
    present = weights.weights_present()
    info = {
        "enabled": present,
        "model": model_name(),
        "dim": dim(),
        "folder": str(weights.models_dir()),
        "runtime": None,
        "loaded": False,
    }
    if present and _encoder is not None:
        info.update(_encoder.status())
        info["model"] = model_name()
    elif present:
        info["runtime"] = "onnx-int8" if all(
            (weights.models_dir() / name).exists() for name in ("vision_int8.onnx", "text_int8.onnx")
        ) else "torch-fp32"
    return info


def embed_texts(texts: list[str]) -> list[list[float]]:
    return encoder().text_vectors(list(texts)).tolist()


def embed_images(images: list[bytes]) -> list[list[float]]:
    return encoder().image_vectors(list(images)).tolist()


def embed_image(data: bytes) -> list[float]:
    return encoder().image_vector(data).tolist()


__all__ = [
    "dim",
    "embed_image",
    "embed_images",
    "embed_texts",
    "enabled",
    "encoder",
    "model_name",
    "status",
]
