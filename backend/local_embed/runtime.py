# -*- coding: utf-8 -*-
"""Инференс ruCLIP: две башни, один 512-мерный вектор на входе.

Рантайм выбирается сам:
* `vision_int8.onnx` + `text_int8.onnx` есть → onnxruntime (≈150 МБ, 5–20 мс);
* иначе → torch на fp32-весах (577 МБ, в разы медленнее, зато без экспорта).

Обе ветки отдают L2-нормированные векторы: косинус превращается в скалярное
произведение, и порог похожести можно сравнивать между рантаймами.

Модель грузится лениво и один раз: импорт `backend.server` не должен платить
за 150 МБ при старте, если векторный поиск так и не позвали.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import numpy as np

from . import preprocess, tokenizer, weights

log = logging.getLogger("pinly.embed")

TEXT_BATCH = 32
IMAGE_BATCH = 8
# Замеры на 12-ядерной машине: 8 потоков — максимум (на 12 время растёт,
# потоки дерутся за кэш). Меньше 4 — заметно медленнее на батче.
DEFAULT_THREADS = 8


def _threads() -> int:
    """Сколько потоков дать onnxruntime: RUCLIP_THREADS, иначе ≤ 8."""
    raw = os.environ.get("RUCLIP_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(DEFAULT_THREADS, os.cpu_count() or 4))


class LocalEncoder:
    """ruCLIP ViT-B/32-224: `text_vectors` и `image_vector(s)`."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else weights.models_dir()
        self._lock = threading.Lock()
        self._sessions: dict[str, object] = {}
        self._torch_model = None

        with open(self.folder / weights.CONFIG, encoding="utf-8") as fh:
            self.config = json.load(fh)
        self.dim = int(self.config["embed_dim"])
        self.context_length = int(self.config["context_length"])
        self.image_size = int(self.config["image_resolution"])
        self.tokenizer = tokenizer.load(self.folder / weights.TOKENIZER)

        if self._onnx_ready():
            self.runtime = "onnx-int8"
        else:
            self.runtime = "torch-fp32"

    # ── имена и состояние ────────────────────────────────────────────────

    @property
    def model_name(self) -> str:
        """Имя для векторов в хранилище: рантайм входит, fp32 и int8 — разные."""
        return f"local-ruclip-b32-{'int8' if self.runtime == 'onnx-int8' else 'fp32'}"

    def _onnx_ready(self) -> bool:
        return all((self.folder / name).exists() for name in ("vision_int8.onnx", "text_int8.onnx"))

    def status(self) -> dict:
        return {
            "model": self.model_name,
            "dim": self.dim,
            "runtime": self.runtime,
            "folder": str(self.folder),
            "loaded": bool(self._sessions) or self._torch_model is not None,
        }

    # ── загрузка ─────────────────────────────────────────────────────────

    def _session(self, name: str):
        session = self._sessions.get(name)
        if session is not None:
            return session
        with self._lock:
            session = self._sessions.get(name)
            if session is None:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = _threads()
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                session = ort.InferenceSession(
                    str(self.folder / name), sess_options=options, providers=["CPUExecutionProvider"]
                )
                self._sessions[name] = session
                log.info("ruCLIP: загружен %s (%s)", name, self.model_name)
        return session

    def _model(self):
        if self._torch_model is None:
            with self._lock:
                if self._torch_model is None:
                    import torch

                    from .model import CLIP

                    torch.set_grad_enabled(False)
                    model = CLIP.build_from_config(self.config)
                    state = torch.load(
                        self.folder / weights.WEIGHTS, map_location="cpu", weights_only=True
                    )
                    model.load_state_dict(state)
                    self._torch_model = model.eval()
                    log.info("ruCLIP: загружен torch fp32 (%s)", self.model_name)
        return self._torch_model

    def warmup(self) -> None:
        """Прогреть обе башни: первый запрос не должен ждать загрузки."""
        self.text_vectors(["прогрев"])
        if self._onnx_ready():
            self._session("vision_int8.onnx")
        else:
            self._model()

    # ── текст ────────────────────────────────────────────────────────────

    def text_vectors(self, texts: list[str]) -> np.ndarray:
        """(n, dim) float32, L2-нормированные."""
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for start in range(0, len(texts), TEXT_BATCH):
            batch = texts[start : start + TEXT_BATCH]
            ids = np.array(
                [self.tokenizer.encode_for_clip(t, self.context_length) for t in batch],
                dtype=np.int64,
            )
            out[start : start + len(batch)] = self._forward_text(ids)
        return out

    def _forward_text(self, ids: np.ndarray) -> np.ndarray:
        if self.runtime == "onnx-int8":
            session = self._session("text_int8.onnx")
            return np.asarray(session.run(None, {"input_ids": ids})[0], dtype=np.float32)
        import torch

        model = self._model()
        with torch.inference_mode():
            tensor = torch.from_numpy(ids)
            x = model.token_embedding(tensor)
            x = x + model.positional_embedding
            x = model.transformer(x.permute(1, 0, 2))
            x = model.ln_final(x.permute(1, 0, 2))
            eos = torch.where(tensor == model.eos_id)[1]
            features = x[torch.arange(x.shape[0]), eos] @ model.text_projection
            features = features / features.norm(dim=-1, keepdim=True)
        return features.numpy().astype(np.float32)

    # ── картинки ─────────────────────────────────────────────────────────

    def image_vectors(self, images: list[bytes]) -> np.ndarray:
        """(n, dim) float32 из байтов файлов."""
        if not images:
            return np.zeros((0, self.dim), dtype=np.float32)
        out = np.zeros((len(images), self.dim), dtype=np.float32)
        for start in range(0, len(images), IMAGE_BATCH):
            batch = images[start : start + IMAGE_BATCH]
            pixels = np.concatenate(
                [preprocess.preprocess_bytes(data, self.image_size) for data in batch], axis=0
            )
            out[start : start + len(batch)] = self._forward_image(pixels)
        return out

    def image_vector(self, data: bytes) -> np.ndarray:
        return self.image_vectors([data])[0]

    def _forward_image(self, pixels: np.ndarray) -> np.ndarray:
        if self.runtime == "onnx-int8":
            session = self._session("vision_int8.onnx")
            return np.asarray(session.run(None, {"pixel_values": pixels})[0], dtype=np.float32)
        import torch

        model = self._model()
        with torch.inference_mode():
            features = model.visual(torch.from_numpy(pixels))
            features = features / features.norm(dim=-1, keepdim=True)
        return features.numpy().astype(np.float32)
