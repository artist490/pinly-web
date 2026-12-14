# -*- coding: utf-8 -*-
"""Инференс переводчика ru↔en: два ONNX-графа Marian, жадная генерация на CPU.

Графы берутся int8 (suffix _int8), если экспортированы — они вчетверо меньше
fp32 и на замерах дают побайтово тот же вывод при 12 мс на прогретой модели.

Почему свой цикл генерации, а не optimum/transformers в рантайме: тот тащит
за собой transformers и torch (~2 ГБ зависимостей) ради цикла из десяти
шагов. Здесь — onnxruntime и `tokenizers` (Rust, без torch), а логика
генерации — сорок строк против графа:

1. encoder(input_ids, attention_mask) → hidden states (один проход);
2. decoder_model([start], …) → logits + KV-кэш (первый шаг, без past);
3. decoder_with_past_model([токен], past) → logits + новый KV (остальные шаги):
   cross-attention KV от энкодера не меняется и переиспользуется, свой KV
   декодера растёт по одному токену за шаг;
4. стоп по eos или потолку токенов. Логит pad-токена глушится (bad_words_ids
   в generation_config): перевод не должен обрываться на «пустом» токене.

Качество против жадного HF-generate сверено в export_onnx.py: выводы обязаны
совпадать токен в токен.
"""

from __future__ import annotations

import logging
import os
import threading

import numpy as np

from . import weights

log = logging.getLogger("pinly.translate")

MAX_NEW_TOKENS = 64  # запросы и подписи короткие; потолок 512 не нужен
# Скольким буквам доверять детект направления: «из 6» — это уже перевод,
# а не смешанная строка вроде «торт cake».
DETECT_MIN_LATIN = 4


def _detect_direction(text: str, target: str | None) -> str:
    """ru→en или en→ru: по преобладающей письменности, target перекрывает."""
    if target in ("en", "ru"):
        return f"{'ru' if target == 'en' else 'en'}-{target}"
    latin = sum(1 for ch in text if ("a" <= ch <= "z") or ("A" <= ch <= "Z"))
    cyrillic = sum(1 for ch in text if "а" <= ch.lower() <= "я")
    return "ru-en" if cyrillic >= latin else "en-ru"


def _threads() -> int:
    """Потоки ORT: TRANSLATE_THREADS перекрывает (тесты ставят 1)."""
    raw = os.environ.get("TRANSLATE_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return 4  # перевод живёт в одном запросе, большему процессу место есть


class Translator:
    """Пара направлений ru↔en: `translate(text, target)` и `roundtrip(text)`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[tuple[str, str], object] = {}
        self._tokenizers: dict[str, object] = {}
        self._configs: dict[str, dict] = {}

    # ── состояние ────────────────────────────────────────────────────────

    def status(self) -> dict:
        ready = weights.status()
        return {
            "enabled": all(ready.values()),
            "directions": ready,
            "loaded": sorted({d for d, _ in self._sessions}),
        }

    # ── загрузка ─────────────────────────────────────────────────────────

    def _session(self, direction: str, graph: str):
        key = (direction, graph)
        session = self._sessions.get(key)
        if session is not None:
            return session
        with self._lock:
            session = self._sessions.get(key)
            if session is None:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = _threads()
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                path = weights.graph_path(direction, graph)
                session = ort.InferenceSession(
                    str(path),
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                )
                self._sessions[key] = session
                log.info("translate: %s/%s загружен", direction, graph)
        return session

    def _tokenizer(self, direction: str):
        tokenizer = self._tokenizers.get(direction)
        if tokenizer is not None:
            return tokenizer
        with self._lock:
            tokenizer = self._tokenizers.get(direction)
            if tokenizer is None:
                from .tokenizer import MarianTokenizerLite

                tokenizer = MarianTokenizerLite(weights.models_dir(direction))
                self._tokenizers[direction] = tokenizer
        return tokenizer

    def _specials(self, direction: str) -> dict:
        cfg = self._configs.get(direction)
        if cfg is None:
            gen = weights.generation_config(direction)
            cfg = {
                "start": int(gen.get("decoder_start_token_id", 32000)),
                "eos": int(gen.get("eos_token_id", 0)),
                "pad": int(gen.get("pad_token_id", gen.get("decoder_start_token_id", 32000))),
            }
            self._configs[direction] = cfg
        return cfg

    # ── генерация ────────────────────────────────────────────────────────

    def translate(self, text: str, target: str | None = None) -> str:
        """Перевод текста. Направление — по письменности, target перекрывает."""
        text = (text or "").strip()
        if not text:
            return ""
        direction = _detect_direction(text, target)
        run = self._generate(direction, text)
        return run.strip()

    def roundtrip(self, text: str) -> tuple[str, float]:
        """Туда-обратно: ru→en→ru и косинус с оригиналом по ruCLIP.

        Это не «улучшатель» перевода, а измеритель: если возврат разъехался с
        оригиналом, перевод ненадёжен и его не стоит отдавать внешним API.
        Косинус считается локальным ruCLIP (backend/local_embed) — он уже в
        памяти, отдельной модели не нужно.
        """
        direct = self.translate(text, target="en")
        back = self.translate(direct, target="ru") if direct else ""
        if not back:
            return direct, 0.0
        from backend import local_embed  # лениво: ruCLIP грузится по требованию

        if not local_embed.enabled():
            return direct, 0.0
        vectors = local_embed.encoder().text_vectors([text, back])
        original, returned = vectors[0], vectors[1]
        cosine = float(np.dot(original, returned))
        return direct, round(cosine, 4)

    def _generate(self, direction: str, text: str) -> str:
        """Жадная генерация: имена present/past берутся из графа, а не угадываются.

        decoder_model отдаёт KV обоих вниманий (своего и cross-attention);
        decoder_with_past_model принимает их на вход и возвращает только свежий
        KV декодера — KV энкодера от шага к шагу не меняется.
        """
        tokenizer = self._tokenizer(direction)
        specials = self._specials(direction)
        encoded = tokenizer.encode(text)  # список id + `</s>` в конце
        input_ids = np.array([encoded], dtype=np.int64)
        attention_mask = np.ones_like(input_ids)

        hidden = self._session(direction, "encoder_model").run(
            None, {"input_ids": input_ids, "attention_mask": attention_mask}
        )[0]

        decoder = self._session(direction, "decoder_model")
        present_names = [
            node.name.removeprefix("present.") for node in decoder.get_outputs()[1:]
        ]
        outputs = decoder.run(
            None,
            {
                "encoder_attention_mask": attention_mask,
                "input_ids": np.array([[specials["start"]]], dtype=np.int64),
                "encoder_hidden_states": hidden,
            },
        )
        logits = outputs[0]
        past = dict(zip(present_names, outputs[1:]))

        generated: list[int] = []
        with_past = self._session(direction, "decoder_with_past_model")
        for _ in range(MAX_NEW_TOKENS):
            scores = logits[0, -1].copy()
            # pad в вершине запрещён генерационным конфигом (bad_words_ids):
            # иначе перевод мог бы оборваться на «пустом» токене
            scores[specials["pad"]] = np.finfo(np.float32).min
            token = int(np.argmax(scores))
            if token == specials["eos"]:
                break
            generated.append(token)

            feed = {
                "encoder_attention_mask": attention_mask,
                "input_ids": np.array([[token]], dtype=np.int64),
            }
            for name, tensor in past.items():
                feed[f"past_key_values.{name}"] = tensor
            outputs = with_past.run(None, feed)
            logits = outputs[0]
            for node, tensor in zip(with_past.get_outputs()[1:], outputs[1:]):
                past[node.name.removeprefix("present.")] = tensor

        return tokenizer.decode(generated)


_instance: Translator | None = None
_instance_lock = threading.Lock()


def instance() -> Translator:
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = Translator()
    return _instance
