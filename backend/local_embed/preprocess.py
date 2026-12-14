# -*- coding: utf-8 -*-
"""Предобработка картинки для ruCLIP: PIL → float32 (1, 3, 224, 224).

Оригинальный процессор (`ruclip.RuCLIPProcessor`) гоняет
`RandomResizedCrop(224, scale=(1., 1.), ratio=(1., 1.))`. При таких
коэффициентах кроп — квадрат со стороной sqrt(w·h), то есть на квадратной
картинке это ровно центр. Для инференса берём центр: случайное смещение
дало бы разные векторы у одного и того же файла.

torchvision не нужен: поворот по EXIF и ресайз уже делает backend/imageops.py,
а здесь остаются кроп, bicubic и нормализация CLIP.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageOps

SIZE = 224
# Нормализация OpenAI CLIP; в config.json ruCLIP те же числа.
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)


def open_image(data: bytes) -> Image.Image:
    """Байты → RGB-картинка с учётом EXIF-ориентации."""
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def preprocess(image: Image.Image, size: int = SIZE) -> np.ndarray:
    """RGB-картинка → нормализованный тензор (1, 3, size, size) float32."""
    w, h = image.size
    if w < 1 or h < 1:
        raise ValueError("пустая картинка")
    # Сторона центрального квадрата: sqrt(w·h) из RatiosRandomResizedCrop,
    # но не больше меньшей стороны — иначе кроп вылезет за границы.
    side = min(int(round((w * h) ** 0.5)), w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    crop = image.crop((left, top, left + side, top + side)).resize((size, size), Image.BICUBIC)
    array = np.asarray(crop, dtype=np.float32) / 255.0
    array = (array - MEAN) / STD
    # HWC → CHW и батч
    return array.transpose(2, 0, 1)[None, ...].astype(np.float32)


def preprocess_bytes(data: bytes, size: int = SIZE) -> np.ndarray:
    return preprocess(open_image(data), size)
