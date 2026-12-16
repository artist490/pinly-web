# -*- coding: utf-8 -*-
"""Инференс локального NSFW-классификатора: onnxruntime, int8, CPU.

Рантайм выбирается сам: `moderation_int8.onnx` + config + preprocessor_config
есть → onnxruntime (int8 ViT-base, ~85–110 МБ, миллисекунды на CPU); нет →
модуль выключен (`enabled()` False), и шаг цензуры в processing.py
пропускается — как ruCLIP без весов не ломает векторный поиск.

Модель грузится лениво и один раз: импорт backend.server не платит за ~100 МБ
при старте, если авто-модерацию так и не позвали.

Логика решения — бинарная: классификатор возвращает вероятности классов из
config.json id2label (обычно {0: "sfw", 1: "nsfw"}). Вердикт приходит
словарём {label: prob}; порог и решение по пину — вызывающий processing.py.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import numpy as np

from . import preprocess, weights

log = logging.getLogger("pinly.moderation")

DEFAULT_THREADS = 8


def _threads() -> int:
    raw = os.environ.get("MODERATION_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(DEFAULT_THREADS, os.cpu_count() or 4))


class LocalModerator:
    """ViT-NSFW классификатор: `classify_image_bytes(bytes) -> {label: prob}`."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else weights.models_dir()
        self._lock = threading.Lock()
        self._session = None
        self._labels: dict[int, str] = {}
        self._size = preprocess.SIZE

    # ── состояние ────────────────────────────────────────────────────────

    @property
    def model_name(self) -> str:
        return "local-nsfw-vitb16-int8"

    def status(self) -> dict:
        return {
            "model": self.model_name,
            "folder": str(self.folder),
            "labels": self._labels,
            "loaded": self._session is not None,
            "enabled": weights.weights_present(),
        }

    # ── загрузка ─────────────────────────────────────────────────────────

    def _session_singleton(self):
        session = self._session
        if session is not None:
            return session
        with self._lock:
            session = self._session
            if session is None:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = _threads()
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                session = ort.InferenceSession(
                    str(self.folder / weights.WEIGHTS), sess_options=options, providers=["CPUExecutionProvider"]
                )
                self._session = session
                try:
                    with open(self.folder / weights.CONFIG, encoding="utf-8") as fh:
                        cfg = json.load(fh)
                    self._labels = {int(k): str(v) for k, v in (cfg.get("id2label") or {}).items()}
                except Exception:
                    self._labels = {0: "sfw", 1: "nsfw"}
                log.info("локальная модерация: загружен %s", self.model_name)
        return session

    def classify_image_bytes(self, data: bytes) -> dict[str, float]:
        """Картинка (байты) → {label: вероятность}. Требует весов."""
        if not weights.weights_present():
            raise RuntimeError("локальная модерация выключена: нет весов")
        pixels = preprocess.preprocess_bytes(data)
        session = self._session_singleton()
        input_name = session.get_inputs()[0].name
        output_name = session.get_outputs()[0].name
        logits = np.asarray(session.run([output_name], {input_name: pixels})[0], dtype=np.float32)
        logits = logits.reshape(-1)
        # softmax: стабильный по max
        shifted = logits - logits.max()
        exp = np.exp(shifted)
        probs = exp / exp.sum()
        labels = self._labels or {0: "sfw", 1: "nsfw"}
        return {labels.get(i, f"class{i}"): float(p) for i, p in enumerate(probs)}


def classify_image_bytes(data: bytes) -> dict[str, float] | None:
    """Синхронная функция для джоб/роутеров. None — модуль выключен/ошибка."""
    if not weights.weights_present():
        return None
    try:
        return _instance().classify_image_bytes(data)
    except Exception:
        log.exception("локальная модерация не сработала")
        return None


def enabled() -> bool:
    """Веса на месте. Без них локальная модерация мягко выключена."""
    return weights.weights_present()


def status() -> dict:
    present = weights.weights_present()
    info = {"enabled": present, "model": "local-nsfw-vitb16-int8", "folder": str(weights.models_dir()), "loaded": False}
    if present:
        info.update(_instance().status())
    return info


# Геттер называется _instance, а не _moderator: имя _moderator держит сам
# объект, и функция с тем же именем молча его подменяла — status() падал
# с 'function' object has no attribute 'status'.
_moderator: "LocalModerator | None" = None
_moderator_lock = threading.Lock()


def _instance() -> LocalModerator:
    global _moderator
    if _moderator is None:
        with _moderator_lock:
            if _moderator is None:
                _moderator = LocalModerator()
    return _moderator


def warmup() -> None:
    """Прогреть сессию: первый запрос не должен ждать загрузки."""
    if weights.weights_present():
        _instance()._session_singleton()


__all__ = ["classify_image_bytes", "enabled", "status", "warmup", "LocalModerator"]
