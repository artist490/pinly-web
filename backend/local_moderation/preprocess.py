# -*- coding: utf-8 -*-
"""Предобработка картинки для NSFW-классификатора: PIL → float32 (1, 3, H, W).

Модель — ViT-base-patch16-224 (`unitary/unbiased-nsfw-classifier`): вход 224×224,
нормализация из `preprocessor_config.json` репозитория (ImageNet mean/std у ViT;
у int8-экспорта те же числа в конфиге). torchvision не нужен: ресайз/кроп/EXIF —
здесь через PIL+numpy, как в local_embed/preprocess.py.

Числа нормализации читаются из preprocessor_config.json, если он есть; иначе
фоллбэк на канонический ViT-B/16-224 (mean/std 0.5, размер 224) — экспорт
переопределил их в конфиге, так что приоритет у файла.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageOps

from . import weights

SIZE = 224
# Фоллбэк ViT (mean/std 0.5 у google/vit-base-patch16-224); реальный экспорт
# пишет свои числа в preprocessor_config.json — приоритет у файла.
DEFAULT_MEAN = np.array([0.5, 0.5, 0.5], dtype=np.float32)
DEFAULT_STD = np.array([0.5, 0.5, 0.5], dtype=np.float32)


def _mean_std() -> tuple[np.ndarray, np.ndarray]:
    cfg = weights.preprocessor_config()
    mean = cfg.get("mean") or cfg.get("image_mean")
    std = cfg.get("std") or cfg.get("image_std")
    if mean is not None and std is not None:
        return np.asarray(mean, dtype=np.float32), np.asarray(std, dtype=np.float32)
    return DEFAULT_MEAN, DEFAULT_STD


def _target_size() -> int:
    cfg = weights.preprocessor_config()
    return int(cfg.get("image_size") or cfg.get("crop_size", {}).get("height") or SIZE)


def open_image(data: bytes) -> Image.Image:
    """Байты → RGB-картинка с учётом EXIF-ориентации."""
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def preprocess(image: Image.Image) -> np.ndarray:
    """RGB-картинка → нормализованный тензор (1, 3, size, size) float32."""
    size = _target_size()
    w, h = image.size
    if w < 1 or h < 1:
        raise ValueError("пустая картинка")
    # Центральный квадрат как в ruCLIP: сторона sqrt(w·h), не больше меньшей.
    side = min(int(round((w * h) ** 0.5)), w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    crop = image.crop((left, top, left + side, top + side)).resize((size, size), Image.BICUBIC)
    array = np.asarray(crop, dtype=np.float32) / 255.0
    mean, std = _mean_std()
    array = (array - mean) / std
    return array.transpose(2, 0, 1)[None, ...].astype(np.float32)


def preprocess_bytes(data: bytes) -> np.ndarray:
    return preprocess(open_image(data))
