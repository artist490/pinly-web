# -*- coding: utf-8 -*-
"""Инференс офлайн-OCR: TrOCR-small-printed, два ONNX-графа, жадная генерация.

Как и у переводчика (backend/translate/runtime.py), рантайм — onnxruntime +
`tokenizers`: transformers и torch в проде не нужны. Логика простая:

1. PIL-картинка → RGB → resize до image_size из preprocessor_config.json
   (384×384) → нормализация (mean/std из конфига, у DeiT 0.5/0.5) →
   NCHW float32;
2. encoder(pixel_values) → hidden states (один проход по ViT);
3. decoder(decoder_input_ids, encoder_hidden_states) → logits; жадно берём
   argmax последнего шага, пока не придёт eos или не упрёмся в max_length;
4. tokenizers-decoder (RoBERTa BPE из tokenizer.json) → текст без
   pad/eos/bos.

Имена входов и выходов берутся из sess.get_inputs()/get_outputs(), а не
хардкодятся: экспорт optimum может назвать их decoder_input_ids или
input_ids, отдать последний hidden state отдельным выходом и т.д.

Если экспорт сделал decoder_with_past_model (кэш KV), цикл его использует;
без такого графа каждый шаг просто подаёт весь префикс decoder_input_ids —
для 48 токенов и d_model 256 это приемлемо.

Исключения самого инференса (битый граф, ошибка ORT) пробрасываются наружу:
конвейер обязан увидеть сбой, а не тихий пустой текст. Пустые/битые байты
картинки и отсутствие весов — штатный случай, возвращается "".
"""

from __future__ import annotations

import io
import logging
import os
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from . import weights

log = logging.getLogger("pinly.ocr")

MODEL_NAME = "local-trocr-small-printed-int8"
DEFAULT_MAX_LENGTH = 48

# PIL-коды ресайза для resample из preprocessor_config (PIL.Image.*).
_PIL_RESAMPLE = {
    0: Image.NEAREST,
    1: Image.LANCZOS,
    2: Image.BILINEAR,
    3: Image.BICUBIC,
    4: Image.BOX,
    5: Image.HAMMING,
}


def _threads() -> int:
    """Потоки ORT: OCR_THREADS перекрывает (тесты ставят 1)."""
    raw = os.environ.get("OCR_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(4, os.cpu_count() or 4))


def open_image(data: bytes) -> Image.Image:
    """Байты → RGB-картинка с учётом EXIF-ориентации."""
    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        rgb = im.convert("RGB")
        rgb.load()
    return rgb


def preprocess_image(
    image: Image.Image,
    size: int = weights.DEFAULT_IMAGE_SIZE,
    mean=None,
    std=None,
    resample: int = 3,
) -> np.ndarray:
    """PIL-картинка → float32 (1, 3, size, size): RGB, resize, нормализация."""
    if image.width < 1 or image.height < 1:
        raise ValueError("пустая картинка")
    rgb = image.convert("RGB")
    method = _PIL_RESAMPLE.get(resample, Image.BICUBIC) if isinstance(resample, int) else Image.BICUBIC
    resized = rgb.resize((size, size), method)
    mean_arr = np.array(mean if mean is not None else weights.DEFAULT_MEAN, dtype=np.float32)
    std_arr = np.array(std if std is not None else weights.DEFAULT_STD, dtype=np.float32)
    if std_arr.shape[-1] != 3:
        std_arr = np.resize(std_arr, 3).astype(np.float32)
    if mean_arr.shape[-1] != 3:
        mean_arr = np.resize(mean_arr, 3).astype(np.float32)
    array = np.asarray(resized, dtype=np.float32) / 255.0
    array = (array - mean_arr) / std_arr
    return array.transpose(2, 0, 1)[None, ...].astype(np.float32)


def preprocess_bytes(data: bytes, **options) -> np.ndarray:
    return preprocess_image(open_image(data), **options)


def _pick(names: list[str], candidates: tuple[str, ...]) -> str | None:
    for candidate in candidates:
        if candidate in names:
            return candidate
    return None


class OcrReader:
    """TrOCR: `read_text(image_bytes, max_length)` → строка."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else weights.models_dir()
        self._lock = threading.Lock()
        self._sessions: dict[str, object] = {}
        self._tokenizer = None
        self._preprocessor: dict | None = None
        self._specials: dict | None = None

    # ── состояние ────────────────────────────────────────────────────────

    def status(self) -> dict:
        present = weights.present()
        return {
            "enabled": present,
            "model": MODEL_NAME,
            "runtime": "onnx-int8",
            "folder": str(self.folder),
            "loaded": bool(self._sessions),
            "files": weights.status(),
        }

    # ── ленивая загрузка ────────────────────────────────────────────────

    def _session(self, graph: str):
        session = self._sessions.get(graph)
        if session is not None:
            return session
        with self._lock:
            session = self._sessions.get(graph)
            if session is None:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = _threads()
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                path = weights.graph_path(graph)
                if not path.exists():
                    raise FileNotFoundError(f"нет ONNX-графа: {path}")
                session = ort.InferenceSession(
                    str(path),
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                )
                self._sessions[graph] = session
                log.info("ocr: %s загружен", path.name)
        return session

    def _tokenizer_obj(self):
        tokenizer = self._tokenizer
        if tokenizer is not None:
            return tokenizer
        with self._lock:
            if self._tokenizer is None:
                from .tokenizer import TrocrTokenizer

                self._tokenizer = TrocrTokenizer(self.folder, self._specials_config())
        return self._tokenizer

    def _specials_config(self) -> dict:
        cached = self._specials
        if cached is None:
            cached = weights.generation_config()
            self._specials = cached
        return cached

    def _preprocess_options(self) -> dict:
        cached = self._preprocessor
        if cached is None:
            cached = weights.preprocessor_config()
            self._preprocessor = cached
        return cached

    # ── распознавание ────────────────────────────────────────────────────

    def read_text(self, image_bytes: bytes, max_length: int = DEFAULT_MAX_LENGTH) -> str:
        """Распознать строку текста на картинке. Пусто/бито — ""."""
        if not image_bytes or not isinstance(image_bytes, (bytes, bytearray, memoryview)):
            return ""
        if not weights.present():
            return ""
        try:
            image = open_image(bytes(image_bytes))
        except Exception:
            # не картинка / обрезанный файл — штатное «текста нет»
            return ""
        options = self._preprocess_options()
        try:
            pixels = preprocess_image(
                image,
                size=int(options["size"]),
                mean=options["image_mean"],
                std=options["image_std"],
                resample=options.get("resample", 3),
            )
        except Exception:
            return ""
        tokens = self._generate(pixels, max_length)
        return self._tokenizer_obj().decode(tokens)

    # ── генерация ────────────────────────────────────────────────────────

    def _generate(self, pixels: np.ndarray, max_length: int) -> list[int]:
        specials = self._specials_config()
        start_id = int(specials["decoder_start_token_id"])
        eos_id = int(specials["eos_token_id"])
        max_tokens = max(1, int(max_length))

        encoder = self._session("encoder_model")
        enc_inputs = [node.name for node in encoder.get_inputs()]
        pixel_name = _pick(enc_inputs, ("pixel_values", "input", "image")) or enc_inputs[0]
        feed = {pixel_name: pixels.astype(np.float32, copy=False)}
        # Если энкодер просит attention_mask — у ViT он всегда единичный.
        mask_name = _pick(enc_inputs, ("attention_mask",))
        if mask_name:
            feed[mask_name] = np.ones((pixels.shape[0], pixels.shape[-2] * pixels.shape[-1]), dtype=np.int64)
        enc_outputs = encoder.run(None, feed)
        hidden = enc_outputs[self._output_index(encoder, ("last_hidden_state", "encoder_hidden_states"))]

        decoder = self._session("decoder_model")
        dec_inputs = [node.name for node in decoder.get_inputs()]
        ids_name = _pick(dec_inputs, ("decoder_input_ids", "input_ids"))
        hidden_name = _pick(dec_inputs, ("encoder_hidden_states",))
        if ids_name is None or hidden_name is None:
            raise RuntimeError(f"ocr: неожиданные входы декодера: {dec_inputs}")
        enc_mask_name = _pick(dec_inputs, ("encoder_attention_mask", "attention_mask"))
        dec_mask_name = _pick(dec_inputs, ("decoder_attention_mask",))
        past_inputs = [name for name in dec_inputs if name not in (ids_name, hidden_name, enc_mask_name, dec_mask_name)]

        logits_index = self._output_index(decoder, ("logits",))
        encoder_mask = np.ones((hidden.shape[0], hidden.shape[1]), dtype=np.int64)

        def base_feed(ids: list[int]) -> dict:
            data = {
                ids_name: np.array([ids], dtype=np.int64),
                hidden_name: hidden,
            }
            if enc_mask_name:
                data[enc_mask_name] = encoder_mask
            if dec_mask_name:
                data[dec_mask_name] = np.ones((1, len(ids)), dtype=np.int64)
            return data

        generated: list[int] = []
        ids = [start_id]

        if past_inputs:
            # В декодере есть KV-кэш: первый шаг — без past, дальше — свежий
            # токен и present-выходы прошлого шага. Имена сверяем по графу.
            with_past = self._session("decoder_with_past_model")
            past = {}
            next_session = decoder
            logits = None
            for step in range(max_tokens):
                if step == 0:
                    outputs = decoder.run(None, base_feed(ids))
                else:
                    feed_next = {
                        ids_name: np.array([[generated[-1]]], dtype=np.int64),
                        hidden_name: hidden,
                    }
                    if enc_mask_name:
                        feed_next[enc_mask_name] = encoder_mask
                    if dec_mask_name:
                        feed_next[dec_mask_name] = np.ones((1, len(generated) + 1), dtype=np.int64)
                    seen = set()
                    for node in with_past.get_inputs():
                        if node.name.startswith("past_key_values.") and node.name not in seen:
                            key = node.name.removeprefix("past_key_values.")
                            if key in past:
                                feed_next[node.name] = past[key]
                            seen.add(node.name)
                    if any(inp.name.startswith("past_key_values.") for inp in with_past.get_inputs()) and not past:
                        #первый present ещё не собран — не должно случаться
                        raise RuntimeError("ocr: кэш декодера не собран")
                    outputs = with_past.run(None, feed_next)
                    next_session = with_past
                logits = outputs[logits_index]
                for node, tensor in zip(next_session.get_outputs(), outputs):
                    if node.name.startswith("present."):
                        past[node.name.removeprefix("present.")] = tensor
                token = int(np.argmax(logits[0, -1]))
                if token == eos_id:
                    break
                generated.append(token)
            return generated

        for _ in range(max_tokens):
            outputs = decoder.run(None, base_feed(ids))
            logits = outputs[logits_index]
            token = int(np.argmax(logits[0, -1]))
            if token == eos_id:
                break
            generated.append(token)
            ids.append(token)
        return generated

    @staticmethod
    def _output_index(session, candidates: tuple[str, ...]) -> int:
        names = [node.name for node in session.get_outputs()]
        for candidate in candidates:
            if candidate in names:
                return names.index(candidate)
        return 0


_instance: OcrReader | None = None
_instance_lock = threading.Lock()


def instance() -> OcrReader:
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = OcrReader()
    return _instance
