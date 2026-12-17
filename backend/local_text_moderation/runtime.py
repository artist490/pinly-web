# -*- coding: utf-8 -*-
"""Инференс локальной текстовой модерации: onnxruntime, CPU, офлайн.

Три независимые ONNX-модели, каждая грузится лениво и один раз:

* toxicity — мультиметочный классификатор rubert-tiny (sigmoid по 5 меткам:
  non-toxic / insult / obscenity / threat / dangerous). Итоговая «токсичность»
  считается как в карточке модели: 1 - p(non-toxic) * (1 - p(dangerous)).
* spam — бинарный rubert-tiny2 (softmax ham/spam).
* url — urlbert-tiny-v6 с головой ealvaradob (softmax legitimate/phishing),
  на вход — нормализованная строка URL (хост в punycode).

Токенизаторы читаются напрямую через `tokenizers` (без transformers/torch):
проекту в рантайме нужен только onnxruntime, как у ruCLIP и NSFW-модели.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import numpy as np

from . import normalize, weights

log = logging.getLogger("pinly.text_moderation")

DEFAULT_THREADS = 4


def _threads() -> int:
    raw = os.environ.get("TEXT_MODERATION_THREADS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(DEFAULT_THREADS, os.cpu_count() or 4))


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max()
    exp = np.exp(shifted)
    return exp / exp.sum()


def _round(value: float) -> float:
    return round(float(value), 4)


class LocalTextModerator:
    """Три классификатора над одним набором весов в `folder`."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = Path(folder) if folder else weights.models_dir()
        self._lock = threading.Lock()
        self._sessions: dict[str, object] = {}
        self._tokenizers: dict[str, object] = {}
        self._configs: dict[str, dict] = {}

    # ── наличие файлов и загрузка ────────────────────────────────────────

    def _files_ok(self, kind: str) -> bool:
        folder = self.folder / kind
        for filename, (low, high) in weights.MODELS[kind].items():
            path = folder / filename
            if not path.exists():
                return False
            size = path.stat().st_size
            if not low <= size <= high:
                return False
        return True

    def _config(self, kind: str) -> dict:
        cached = self._configs.get(kind)
        if cached is not None:
            return cached
        with open(self.folder / kind / "config.json", encoding="utf-8") as fh:
            cfg = json.load(fh)
        self._configs[kind] = cfg
        return cfg

    def _labels(self, kind: str) -> dict[int, str]:
        raw = self._config(kind).get("id2label") or {}
        return {int(k): str(v) for k, v in raw.items()}

    def _tokenizer(self, kind: str):
        tok = self._tokenizers.get(kind)
        if tok is not None:
            return tok
        from tokenizers import Tokenizer

        with self._lock:
            tok = self._tokenizers.get(kind)
            if tok is None:
                tok = Tokenizer.from_file(str(self.folder / kind / "tokenizer.json"))
                # Все три модели принимают динамическую длину; padding из
                # tokenizer.json (у спама 128) только тратит CPU.
                tok.no_padding()
                tok.no_truncation()
                max_length = int(self._config(kind).get("max_length") or 512)
                tok.enable_truncation(max_length=max_length)
                self._tokenizers[kind] = tok
        return tok

    def _session(self, kind: str):
        session = self._sessions.get(kind)
        if session is not None:
            return session
        import onnxruntime as ort

        with self._lock:
            session = self._sessions.get(kind)
            if session is None:
                options = ort.SessionOptions()
                options.intra_op_num_threads = _threads()
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                session = ort.InferenceSession(
                    str(self.folder / kind / "model.onnx"),
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                )
                self._sessions[kind] = session
                log.info("текстовая модерация: загружена модель %s", kind)
        return session

    def _logits(self, kind: str, text: str) -> np.ndarray:
        tok = self._tokenizer(kind)
        session = self._session(kind)
        encoded = tok.encode(text)
        ids = np.asarray([encoded.ids], dtype=np.int64)
        mask = np.asarray([encoded.attention_mask], dtype=np.int64)
        feed: dict[str, np.ndarray] = {}
        for inp in session.get_inputs():
            if inp.name == "input_ids":
                feed[inp.name] = ids
            elif inp.name == "attention_mask":
                feed[inp.name] = mask
            elif inp.name == "token_type_ids":
                feed[inp.name] = np.zeros_like(ids)
        out = session.run(None, feed)[0]
        return np.asarray(out, dtype=np.float32).reshape(-1)

    # ── отдельные классификаторы ─────────────────────────────────────────

    def toxicity(self, text: str) -> dict:
        """Мультиметки токсичности; итог `toxic` — как в карточке модели."""
        logits = self._logits("toxicity", text)
        probs = 1.0 / (1.0 + np.exp(-logits))
        labels = self._labels("toxicity") or {
            0: "non-toxic",
            1: "insult",
            2: "obscenity",
            3: "threat",
            4: "dangerous",
        }
        raw: dict[str, float] = {}
        for index, prob in enumerate(probs):
            raw[labels.get(index, f"class{index}")] = float(prob)
        non_toxic = raw.get("non-toxic", 0.0)
        dangerous = raw.get("dangerous", 0.0)
        result = {
            "toxic": _round(1.0 - non_toxic * (1.0 - dangerous)),
            "non_toxic": _round(non_toxic),
            "insult": _round(raw.get("insult", 0.0)),
            "obscenity": _round(raw.get("obscenity", 0.0)),
            "threat": _round(raw.get("threat", 0.0)),
            "dangerous": _round(dangerous),
        }
        return result

    def spam(self, text: str) -> dict:
        logits = self._logits("spam", text)
        probs = _softmax(logits)
        labels = self._labels("spam") or {0: "ham", 1: "spam"}
        out: dict[str, float] = {}
        for index, prob in enumerate(probs):
            out[labels.get(index, f"class{index}")] = _round(prob)
        return {
            "spam": out.get("spam", _round(probs[-1])),
            "ham": out.get("ham", _round(probs[0])),
        }

    def phishing(self, url: str) -> dict:
        normalized = normalize.normalize_url(url)
        host = normalize.host_of(normalized)
        trusted = normalize.is_trusted_host(host)
        suspicious = normalize.suspicious_reasons(normalized)
        if trusted:
            # известная площадка — модель не гоняем (иначе dzen.ru,
            # disk.yandex.ru, youtu.be получают phishing ~0.98)
            return {
                "url": url,
                "normalized": normalized,
                "phishing": 0.0,
                "suspicious": [],
                "trusted": True,
            }
        logits = self._logits("url", normalized)
        probs = _softmax(logits)
        labels = self._labels("url") or {0: "legitimate", 1: "phishing"}
        idx = next((i for i, name in labels.items() if name == "phishing"), 1)
        score = float(probs[idx]) if idx < len(probs) else float(probs[-1])
        return {
            "url": url,
            "normalized": normalized,
            "phishing": _round(score),
            "suspicious": suspicious,
            "trusted": False,
        }

    # ── общий проход ─────────────────────────────────────────────────────

    def analyze(
        self,
        text: str | None,
        urls: list[str] | tuple[str, ...] | None = None,
    ) -> dict:
        """Скоринги по одному тексту: токсичность, спам, фишинг ссылок.

        Недоступная модель не роняет проход: поле остаётся None, вид попадает
        в `skipped` — вызывающий решает, считать ли это нарушением/ошибкой.
        """
        clean = " ".join((text or "").split())
        out: dict = {"toxicity": None, "spam": None, "phishing": None, "skipped": []}

        if self._files_ok("toxicity") and clean:
            # «пин» в токсичных датасетах — сленговое оскорбление; доменное
            # слово сайта маскируем, чтобы заголовки про пины не отклонялись
            out["toxicity"] = self.toxicity(normalize.mask_domain_terms(clean))
        else:
            out["skipped"].append("toxicity")

        if self._files_ok("spam") and clean:
            out["spam"] = self.spam(clean)
        else:
            out["skipped"].append("spam")

        url_list = normalize.extract_urls(text, urls)
        if self._files_ok("url"):
            checked = [self.phishing(url) for url in url_list]
            out["phishing"] = {
                "urls": checked,
                "max": max((item["phishing"] for item in checked), default=0.0),
            }
        else:
            out["skipped"].append("url")
        return out

    def warmup(self) -> None:
        """Прогреть все доступные модели: первый запрос не ждёт загрузки."""
        for kind in weights.MODELS:
            if self._files_ok(kind):
                self._session(kind)
                self._tokenizer(kind)
        if self._files_ok("toxicity"):
            self.toxicity("прогрев")
        if self._files_ok("spam"):
            self.spam("прогрев")
        if self._files_ok("url"):
            self.phishing("https://example.com/")

    def status(self) -> dict:
        models: dict[str, dict] = {}
        for kind in weights.MODELS:
            ok = self._files_ok(kind)
            info: dict = {"present": ok, "loaded": kind in self._sessions}
            if ok:
                try:
                    info["model"] = self._config(kind).get("model")
                except Exception:
                    pass
            models[kind] = info
        return {
            "enabled": any(item["present"] for item in models.values()),
            "folder": str(self.folder),
            "models": models,
        }


_instance_tm: "LocalTextModerator | None" = None
_instance_lock = threading.Lock()


def instance() -> LocalTextModerator:
    global _instance_tm
    if _instance_tm is None:
        with _instance_lock:
            if _instance_tm is None:
                _instance_tm = LocalTextModerator()
    return _instance_tm


def analyze_text(
    text: str | None,
    urls: list[str] | tuple[str, ...] | None = None,
) -> dict | None:
    """Скоринги текста; None — весов нет совсем (модерация выключена)."""
    if not weights.weights_present():
        return None
    return instance().analyze(text, urls)


def enabled() -> bool:
    return weights.weights_present()


def status() -> dict:
    return instance().status()


def warmup() -> None:
    if weights.weights_present():
        instance().warmup()


__all__ = [
    "LocalTextModerator",
    "analyze_text",
    "enabled",
    "instance",
    "status",
    "warmup",
    "weights",
]
