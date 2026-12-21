# -*- coding: utf-8 -*-
"""RAM++ (Recognize Anything Plus) — общий теггер изображений, int8 ONNX.

Модель: xinyu1205/recognize-anything-plus-model (Apache-2.0), ONNX-экспорт и
int8-квантование — anakhiu/ram-plus-onnx-int8 (Apache-2.0).
4585 английских тегов (объекты, сцены, атрибуты), вход 384×384 float32,
выход — 4585 логитов; вероятность = sigmoid(логит), тег срабатывает при
превышении своего порога из ram_tag_list_threshold.txt.

Модель грузится лениво: импорт backend.server не должен платить за 873 МБ,
если теггер так и не позвали. Препроцессинг повторяет ram/transform.py:
квадратный squash-ресайз 384×384 (не кроп и не letterbox), ImageNet mean/std.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from pathlib import Path

import numpy as np
from PIL import Image

log = logging.getLogger("pinly.ram")

MODEL_FILE = "ram_plus_int8.onnx"
TAGS_FILE = "ram_tag_list.txt"
THRESHOLDS_FILE = "ram_tag_list_threshold.txt"
INPUT_SIZE = 384
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def models_dir() -> Path:
    override = os.environ.get("RAM_TAGGER_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "models" / "ram-plus"


def _threads() -> int:
    raw = os.environ.get("RAM_TAGGER_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(8, os.cpu_count() or 4))


class RamTagger:
    """RAM++ int8: теги картинки по порогам официального репозитория."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else models_dir()
        self._lock = threading.Lock()
        self._session = None
        self._tags: list[str] | None = None
        self._thresholds: np.ndarray | None = None

    def files_ready(self) -> bool:
        return all(
            (self.folder / name).is_file()
            for name in (MODEL_FILE, TAGS_FILE, THRESHOLDS_FILE)
        )

    def enabled(self) -> bool:
        return self.files_ready()

    def status(self) -> dict:
        return {
            "enabled": self.enabled(),
            "loaded": self._session is not None,
            "folder": str(self.folder),
            "model": MODEL_FILE,
            "labels": len(self._tags) if self._tags else None,
        }

    def _load(self) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime as ort

            tags = [
                line.strip()
                for line in (self.folder / TAGS_FILE).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            thresholds = np.array(
                [
                    float(line.strip())
                    for line in (self.folder / THRESHOLDS_FILE)
                    .read_text(encoding="utf-8")
                    .splitlines()
                    if line.strip()
                ],
                dtype=np.float32,
            )
            if not tags or len(tags) != len(thresholds):
                raise RuntimeError(
                    f"ram_tagger: теги ({len(tags)}) и пороги ({len(thresholds)}) не сходятся"
                )
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = _threads()
            opts.inter_op_num_threads = 1
            session = ort.InferenceSession(
                str(self.folder / MODEL_FILE),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._tags = tags
            self._thresholds = thresholds
            self._session = session

    @staticmethod
    def _preprocess(data: bytes) -> np.ndarray:
        with Image.open(io.BytesIO(data)) as img:
            # squash-ресайз без сохранения пропорций — ровно как в ram/transform.py
            rgb = img.convert("RGB").resize((INPUT_SIZE, INPUT_SIZE), Image.Resampling.BILINEAR)
            arr = np.asarray(rgb, dtype=np.float32) / 255.0
        arr = (arr - MEAN) / STD
        arr = np.transpose(arr, (2, 0, 1))
        return np.ascontiguousarray(arr[None, ...], dtype=np.float32)

    def tag(self, data: bytes, limit: int = 8) -> list[tuple[str, float]]:
        """Теги картинки: [(tag, probability)] по убыванию уверенности."""
        if not self.enabled():
            return []
        self._load()
        batch = self._preprocess(data)
        logits = self._session.run(["output"], {"input": batch})[0][0].astype(np.float32)
        # численно устойчивая сигмоида
        probs = np.where(
            logits >= 0,
            1.0 / (1.0 + np.exp(-logits)),
            np.exp(logits) / (1.0 + np.exp(logits)),
        )
        firing = np.nonzero(probs > self._thresholds)[0]
        if firing.size == 0:
            return []
        firing = firing[np.argsort(-probs[firing])][: max(1, int(limit))]
        return [(self._tags[int(i)], float(probs[int(i)])) for i in firing]


_instance: RamTagger | None = None
_instance_lock = threading.Lock()


def instance() -> RamTagger:
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = RamTagger()
    return _instance


def enabled() -> bool:
    return instance().enabled()


def status() -> dict:
    return instance().status()


def tag_image(data: bytes, limit: int = 8) -> list[tuple[str, float]]:
    return instance().tag(data, limit)
