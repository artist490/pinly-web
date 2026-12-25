# -*- coding: utf-8 -*-
"""Инференс BLIP image captioning на ONNX Runtime (CPU, ленивая загрузка).

Поддерживаются оба варианта экспорта optimum:
* раздельные `vision_model.onnx` + `decoder_model.onnx` (энкодер считается
  один раз, декодер крутится по токенам);
* один общий `model.onnx` с входами `pixel_values` и `decoder_input_ids`.

Имена входов не хардкодятся — читаются из `session.get_inputs()`.
Pixel values: PIL RGB → resize 384×384 → нормализация BLIP → float32 NCHW.
Генерация жадная: argmax на каждом шаге до EOS или `max_new_tokens`.
"""

from __future__ import annotations

import io
import json
import logging
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from . import weights

log = logging.getLogger("pinly.caption")

SIZE = 384
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
MAX_NEW_TOKENS = 24
DEFAULT_THREADS = 4

_DECODER_INPUT_NAMES = ("decoder_input_ids", "input_ids", "decoder_input")
_ENCODER_INPUT_NAMES = ("encoder_hidden_states", "encoder_outputs", "hidden_states")


def _threads() -> int:
    import os

    raw = os.environ.get("CAPTION_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(DEFAULT_THREADS, os.cpu_count() or 4))


def preprocess_bytes(data: bytes, size: int = SIZE) -> np.ndarray:
    """Байты картинки → (1, 3, size, size) float32, нормализация BLIP."""
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGB")
    if im.width < 1 or im.height < 1:
        raise ValueError("пустая картинка")
    im = im.resize((size, size), Image.BICUBIC)
    array = np.asarray(im, dtype=np.float32) / 255.0
    array = (array - MEAN) / STD
    return array.transpose(2, 0, 1)[None, ...].astype(np.float32)


class CaptionModel:
    """Ленивая ONNX-обёртка над BLIP captioning."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else weights.models_dir()
        self._lock = threading.Lock()
        self._sessions: dict[str, object] = {}
        self._tokenizer = None
        self.config = weights.config(self.folder)

        vision_cfg = self.config.get("vision_config") or {}
        self.image_size = int(vision_cfg.get("image_size") or SIZE)

        text_cfg = self.config.get("text_config") or {}
        self.pad_id = int(self.config.get("pad_token_id", text_cfg.get("pad_token_id", 0)))
        self.eos_id = int(self.config.get("eos_token_id", text_cfg.get("eos_token_id", 102)))
        self.bos_id = int(self.config.get("bos_token_id", text_cfg.get("bos_token_id", 30522)))
        self.decoder_start_id = int(
            self.config.get("decoder_start_token_id", text_cfg.get("decoder_start_token_id", self.bos_id))
        )
        self.max_new_tokens = int(self.config.get("max_new_tokens") or MAX_NEW_TOKENS)

    # ── состояние ────────────────────────────────────────────────────────

    @property
    def runtime(self) -> str:
        if (self.folder / weights.SINGLE_GRAPH).exists():
            return "onnx-single"
        if (self.folder / "vision_model.onnx").exists():
            return "onnx-vision-decoder"
        return "onnx"

    def status(self) -> dict:
        return {
            "model": weights.MODEL_REPO,
            "license": weights.MODEL_LICENSE,
            "runtime": self.runtime,
            "folder": str(self.folder),
            "loaded": bool(self._sessions),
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
                log.info("caption: загружен %s (%s)", name, weights.MODEL_REPO)
        return session

    def _tokenizer_obj(self):
        if self._tokenizer is None:
            from tokenizers import Tokenizer

            self._tokenizer = Tokenizer.from_file(str(self.folder / weights.TOKENIZER_FILE))
        return self._tokenizer

    # ── инференс ─────────────────────────────────────────────────────────

    def caption(self, data: bytes) -> str:
        """Байты картинки → английская подпись (или '' при неудаче)."""
        if not data:
            return ""
        try:
            pixels = preprocess_bytes(data, self.image_size)
        except Exception as exc:  # битый файл
            log.warning("caption: картинка не декодируется: %s", exc)
            return ""

        if (self.folder / weights.SINGLE_GRAPH).exists():
            ids = self._greedy_single(pixels)
        else:
            ids = self._greedy_encoder_decoder(pixels)
        if not ids:
            return ""
        try:
            text = self._tokenizer_obj().decode(ids, skip_special_tokens=True)
        except Exception as exc:
            log.warning("caption: токенизатор не смог декодировать: %s", exc)
            return ""
        return " ".join(text.split())

    @staticmethod
    def _input_names(session) -> set[str]:
        return {item.name for item in session.get_inputs()}

    @staticmethod
    def _argmax(logits: np.ndarray) -> int:
        last = np.asarray(logits)
        if last.ndim == 3:
            last = last[0, -1]
        elif last.ndim == 2:
            last = last[-1]
        return int(np.argmax(last))

    def _greedy_encoder_decoder(self, pixels: np.ndarray) -> list[int]:
        vision = self._session("vision_model.onnx")
        decoder = self._session("decoder_model.onnx")

        vision_inputs = self._input_names(vision)
        vision_feed = {}
        if "pixel_values" in vision_inputs:
            vision_feed["pixel_values"] = pixels
        else:
            # нестандартное имя единственного входа
            first = vision.get_inputs()[0].name
            vision_feed[first] = pixels
        encoded = vision.run(None, vision_feed)[0]

        decoder_inputs = self._input_names(decoder)
        encoder_name = next((n for n in _ENCODER_INPUT_NAMES if n in decoder_inputs), None)
        tokens_name = next((n for n in _DECODER_INPUT_NAMES if n in decoder_inputs), None)
        if tokens_name is None:
            log.warning("caption: не найден вход токенов у decoder_model.onnx: %s", decoder_inputs)
            return []

        ids = [self.decoder_start_id]
        for _ in range(self.max_new_tokens):
            feed = {tokens_name: np.array([ids], dtype=np.int64)}
            if encoder_name is not None:
                feed[encoder_name] = encoded
            if "encoder_attention_mask" in decoder_inputs:
                feed["encoder_attention_mask"] = np.ones(encoded.shape[:2], dtype=np.int64)
            logits = decoder.run(None, feed)[0]
            next_id = self._argmax(logits)
            if next_id == self.eos_id:
                break
            ids.append(next_id)
        return ids[1:]

    def _greedy_single(self, pixels: np.ndarray) -> list[int]:
        session = self._session(weights.SINGLE_GRAPH)
        inputs = self._input_names(session)
        tokens_name = next((n for n in _DECODER_INPUT_NAMES if n in inputs), None)
        if tokens_name is None or "pixel_values" not in inputs:
            log.warning("caption: неожиданные входы model.onnx: %s", inputs)
            return []
        ids = [self.decoder_start_id]
        for _ in range(self.max_new_tokens):
            feed = {
                "pixel_values": pixels,
                tokens_name: np.array([ids], dtype=np.int64),
            }
            logits = session.run(None, feed)[0]
            next_id = self._argmax(logits)
            if next_id == self.eos_id:
                break
            ids.append(next_id)
        return ids[1:]

    # для тестов/отладки: чтение config без загрузки моделей
    def read_config(self) -> dict:
        path = self.folder / "config.json"
        if not path.exists():
            return {}
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)


_INSTANCE: CaptionModel | None = None
_INSTANCE_LOCK = threading.Lock()


def instance() -> CaptionModel:
    global _INSTANCE
    if _INSTANCE is None:
        with _INSTANCE_LOCK:
            if _INSTANCE is None:
                _INSTANCE = CaptionModel()
    return _INSTANCE
