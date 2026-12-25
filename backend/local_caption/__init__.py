# -*- coding: utf-8 -*-
"""Офлайн alt-подписи для картинок пина: теги RAM++ + опциональный BLIP.

Публичный API:
* `alt_from_tags(tags)` — основной путь без новых весов: человекочитаемая
  фраза из тегов RAM++ с локализацией через `backend.tag_translations`
  (если модуль ещё не готов/недоступен — фолбэк на английские теги);
* `caption_image(image_bytes)` — подпись локальной ONNX-моделью BLIP
  (пусто, если весов нет или картинка не распознана);
* `generate_alt(image_bytes=None, tags=None)` — порядок фолбэков:
  включённая модель + картинка → caption модели; иначе/при ошибке/пустом
  результате → `alt_from_tags(tags)`; пустые входы → "";
* `enabled()`, `status()` — доступность модели и диагностика.

Модель грузится лениво: импорт модуля не трогает диск и onnxruntime.
"""

from __future__ import annotations

import logging
import re
import threading

from . import weights

log = logging.getLogger("pinly.caption")

MAX_TAGS = 5
MAX_TAG_LEN = 40
MAX_ALT_LEN = 200

_model = None
_lock = threading.Lock()

_TAG_STRIP_RE = re.compile(r"[\s,_\-;:.!?]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def enabled() -> bool:
    """Веса caption-модели на месте. Без них alt собирается из тегов."""
    return weights.weights_present()


def instance():
    """Синглтон ONNX-модели captioning. Грузится при первом обращении."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from .runtime import CaptionModel

                _model = CaptionModel()
    return _model


def status() -> dict:
    info = weights.status()
    info["runtime"] = None
    info["loaded"] = bool(_model is not None and getattr(_model, "_sessions", None))
    if info["enabled"]:
        if _model is not None:
            info.update(_model.status())
            info["loaded"] = bool(getattr(_model, "_sessions", None))
        else:
            folder = weights.models_dir()
            if (folder / weights.SINGLE_GRAPH).exists():
                info["runtime"] = "onnx-single"
            else:
                info["runtime"] = "onnx-vision-decoder"
    info["fallback"] = "alt_from_tags"
    return info


# ── теги ──────────────────────────────────────────────────────────────────


def _clean_tags(tags) -> list[str]:
    """Очистка тегов: пробелы/подчёркивания, мусор, дубли, лимит MAX_TAGS."""
    if not tags:
        return []
    if isinstance(tags, str):
        tags = [tags]
    result: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        if raw is None:
            continue
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8", "ignore")
            except Exception:
                continue
        if not isinstance(raw, str):
            continue
        text = raw.replace("_", " ").strip()
        text = _MULTI_SPACE_RE.sub(" ", text)
        text = text.strip(" ,.;:!?-")
        if not text:
            continue
        # чисто числовые/пунктуационные «теги» бесполезны для alt
        if not any(ch.isalpha() for ch in text):
            continue
        if len(text) > MAX_TAG_LEN:
            text = text[:MAX_TAG_LEN].rstrip(" ,.;:!?-")
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) >= MAX_TAGS:
            break
    return result


def _localize_tags(tags: list[str]) -> list[str]:
    """Локализация через backend.tag_translations с ленивым импортом.

    Модуль переводит теги RAM++ на русский. Если его ещё нет (параллельная
    разработка) или он упал — возвращаем исходные английские теги.
    """
    if not tags:
        return []
    try:
        from backend import tag_translations  # type: ignore
    except ImportError:
        try:
            from .. import tag_translations  # type: ignore
        except Exception:
            return list(tags)
    except Exception:
        return list(tags)
    try:
        localize_tags = getattr(tag_translations, "localize_tags", None)
        if callable(localize_tags):
            localized = localize_tags(list(tags))
            if isinstance(localized, (list, tuple)) and len(localized) == len(tags):
                return [
                    str(loc).strip() if loc and str(loc).strip() else src
                    for loc, src in zip(localized, tags)
                ]
    except Exception as exc:
        log.debug("caption: localize_tags недоступен: %s", exc)
    try:
        localize_tag = getattr(tag_translations, "localize_tag", None)
        if callable(localize_tag):
            out = []
            for tag in tags:
                try:
                    loc = localize_tag(tag)
                except Exception:
                    loc = None
                out.append(str(loc).strip() if loc and str(loc).strip() else tag)
            return out
    except Exception as exc:
        log.debug("caption: localize_tag недоступен: %s", exc)
    return list(tags)


def alt_from_tags(tags) -> str:
    """Русская alt-подпись из тегов RAM++; пустой/неинформативный вход → ''."""
    cleaned = _clean_tags(tags)
    if not cleaned:
        return ""
    localized = _localize_tags(cleaned)
    # чистим локализованные на случай мусора от внешнего словаря
    final: list[str] = []
    seen: set[str] = set()
    for tag in localized:
        text = _MULTI_SPACE_RE.sub(" ", str(tag or "").strip()).strip(" ,.;:!?-")
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        final.append(text)
        if len(final) >= MAX_TAGS:
            break
    if not final:
        return ""

    prefix = "Изображение: "
    suffix = "."
    # собираем по словам, чтобы итог не превысил MAX_ALT_LEN
    parts: list[str] = []
    for tag in final:
        candidate = (", ".join(parts + [tag])) if parts else tag
        if len(prefix) + len(candidate) + len(suffix) > MAX_ALT_LEN:
            if not parts:
                avail = MAX_ALT_LEN - len(prefix) - len(suffix)
                if avail > 2:
                    parts.append(tag[: avail - 1].rstrip() + "…")
            break
        parts.append(tag)
    if not parts:
        return ""
    return f"{prefix}{', '.join(parts)}{suffix}"


# ── модель ────────────────────────────────────────────────────────────────


def caption_image(image_bytes: bytes) -> str:
    """Подпись картинки локальной моделью; '' если модель выключена/ошибка."""
    if not image_bytes or not enabled():
        return ""
    try:
        text = instance().caption(image_bytes)
    except Exception as exc:
        log.warning("caption: ошибка модели, откат на теги: %s", exc)
        return ""
    return " ".join(str(text or "").split()).strip()


def generate_alt(image_bytes: bytes | None = None, tags: list[str] | None = None) -> str:
    """Alt с фолбэками: caption модели → теги → ''."""
    if image_bytes and enabled():
        try:
            text = caption_image(image_bytes)
        except Exception as exc:  # модель упала — не роняем публикацию
            log.warning("caption: caption_image упал, откат на теги: %s", exc)
            text = ""
        if text:
            return text
    return alt_from_tags(tags or [])


__all__ = [
    "alt_from_tags",
    "caption_image",
    "enabled",
    "generate_alt",
    "instance",
    "status",
    "weights",
]
