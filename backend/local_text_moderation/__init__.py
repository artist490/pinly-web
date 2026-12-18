# -*- coding: utf-8 -*-
"""Локальная текстовая модерация: мат/токсичность, спам и фишинг-ссылки.

Три маленькие ONNX-модели на CPU, без ключей и сети (веса в
`backend/models/text-moderation/`, см. EXPORT.md):

* `toxicity` — `cointegrated/rubert-tiny-toxicity` (MIT), int8 11.9 МБ:
  метки non-toxic / insult / obscenity / threat / dangerous. Покрывает
  оскорбления, нецензурную лексику, угрозы и «неуместный» текст;
* `spam` — `chuykovma/russian-spam-classifier-ru-onnx`, int8 29 МБ:
  rubert-tiny2, бинарный ham/spam по русским сообщениям;
* `url` — `CrabInHoney/urlbert-tiny-v6` + голова ealvaradob (Apache-2.0),
  ONNX 9.9 МБ: фишинг по строке URL (хост перед проверкой → punycode).

Публичный API:
* `enabled()` — есть ли хотя бы одна модель; `status()` — диагностика;
* `assess(text, urls)` — полный вердикт: scores, violations, verdict
  (`pass`/`rejected`), summary по-русски и причина для очереди жалоб;
* `rejection_message(assessment, prefix)` — текст ошибки для API.

Пороги читаются из env на каждый вызов (меняются без перезапуска тестов):
  TEXT_TOXIC_THRESHOLD=0.75, TEXT_SPAM_THRESHOLD=0.80, TEXT_PHISHING_THRESHOLD=0.50.

Нет весов — `assess` возвращает pass/skipped (сайт работает без модерации
текста). Ошибка инференса пробрасывается: вызывающий сам выбирает политику
(пин в processing.py — fail-closed `failed`, комментарий — fail-open, чтобы
сбой модели не ломал общение).
"""

from __future__ import annotations

import os

from . import normalize, weights
from .runtime import (
    LocalTextModerator,
    analyze_text,
    enabled,
    instance,
    status,
    warmup,
)

DEFAULT_TOXIC_THRESHOLD = 0.75
DEFAULT_SPAM_THRESHOLD = 0.80
DEFAULT_PHISHING_THRESHOLD = 0.50


def _threshold(env: str, default: float) -> float:
    raw = os.environ.get(env, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def thresholds() -> dict:
    return {
        "toxicity": _threshold("TEXT_TOXIC_THRESHOLD", DEFAULT_TOXIC_THRESHOLD),
        "spam": _threshold("TEXT_SPAM_THRESHOLD", DEFAULT_SPAM_THRESHOLD),
        "phishing": _threshold("TEXT_PHISHING_THRESHOLD", DEFAULT_PHISHING_THRESHOLD),
    }


def _toxic_label(tox: dict) -> str:
    """Что именно сработало — для человекочитаемого summary."""
    if float(tox.get("obscenity", 0.0)) >= 0.5:
        return "нецензурная лексика"
    if float(tox.get("threat", 0.0)) >= 0.5:
        return "угроза"
    if float(tox.get("insult", 0.0)) >= 0.5:
        return "оскорбления или нецензурная лексика"
    return "токсичный текст"


def assess(
    text: str | None,
    urls: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Полный вердикт по тексту и ссылкам.

    None от analyze_text (весов нет) превращается в pass/skipped. Исключение
    инференса не глотаем — оно поднимается выше.
    """
    limits = thresholds()
    result = analyze_text(text, urls)
    if result is None:
        return {
            "verdict": "pass",
            "skipped": True,
            "reason": "disabled",
            "violations": [],
            "thresholds": limits,
            "summary": "",
            "reportReason": "offensive",
        }

    violations: list[dict] = []
    tox = result.get("toxicity")
    if tox and float(tox.get("toxic", 0.0)) >= limits["toxicity"]:
        violations.append(
            {
                "type": "toxicity",
                "score": tox["toxic"],
                "label": _toxic_label(tox),
            }
        )
    spam = result.get("spam")
    if spam and float(spam.get("spam", 0.0)) >= limits["spam"]:
        violations.append({"type": "spam", "score": spam["spam"]})
    phish = result.get("phishing")
    if phish and phish.get("urls"):
        # фишинг — только когда совпали модель и структурный признак
        # (IP, бренд в домене, цифры, короткая ссылка, TLD, слова в пути);
        # доверенные площадки уже отсеяны до инференса
        candidates = [
            item
            for item in phish["urls"]
            if not item.get("trusted")
            and item.get("suspicious")
            and float(item.get("phishing", 0.0)) >= limits["phishing"]
        ]
        if candidates:
            worst = max(candidates, key=lambda item: float(item.get("phishing", 0.0)))
            url = str(worst.get("url") or "")
            violations.append(
                {
                    "type": "phishing",
                    "score": worst["phishing"],
                    "url": url,
                    "host": normalize.url_host(url),
                    "signals": worst.get("suspicious") or [],
                }
            )

    summaries: list[str] = []
    for violation in violations:
        pct = round(float(violation["score"]) * 100)
        kind = violation["type"]
        if kind == "toxicity":
            summaries.append(f"{violation['label']} ({pct}%)")
        elif kind == "spam":
            summaries.append(f"спам или реклама ({pct}%)")
        elif kind == "phishing":
            summaries.append(f"фишинговая ссылка {violation.get('host', '')} ({pct}%)")

    types = {item["type"] for item in violations}
    report_reason = "offensive" if "toxicity" in types else "spam"

    # Лексиконный мат (отдельным словом или слитно, в т.ч. после leet/punct):
    # нейросеть такие пропускает (разбавление длинным контекстом и мусорный
    # BPE-токен при склейке). Принудительно в токсичность, если текст вообще
    # был. Не срабатывает при выключенных весах — вердикт pass выше по коду.
    if text and "toxicity" not in types:
        hits = normalize.profanity_hits(text)
        if hits:
            violations.append(
                {"type": "toxicity", "score": 0.99, "label": "нецензурная лексика"}
            )
            types.add("toxicity")
            report_reason = "offensive"
            summaries.append("нецензурная лексика (лексикон)")
    return {
        **result,
        "thresholds": limits,
        "violations": violations,
        "verdict": "rejected" if violations else "pass",
        "summary": "; ".join(summaries),
        "reportReason": report_reason,
    }


def rejection_message(assessment: dict, prefix: str = "Текст") -> str:
    """Короткая причина отказа для ответа API (её показывает форма)."""
    summary = str(assessment.get("summary") or "нарушение правил")
    return f"{prefix} отклонён: {summary}"


__all__ = [
    "LocalTextModerator",
    "assess",
    "enabled",
    "instance",
    "normalize",
    "rejection_message",
    "status",
    "thresholds",
    "warmup",
    "weights",
]
