# Авто-модерация публикуемых пинов через nemotron-3.5-super-vl:free
# (crowllm.com/v1, ключ CROWLLM_API_KEY).
#
# Модель — «решающая»: принимает текст и картинку (base64), возвращает
# вероятности «да» по набору вопросов (noul). Вердикт не финален: пин
# мягко скрывается (pins.is_hidden) и падает в существующую очередь жалоб
# /api/admin/reports с reason='offensive' и пометкой auto_review=1 для
# финального решения человеком. Без ключа — интеграция отключена, сайт
# работает как прежде.
#
# Картинка обложки читается с диска (локальные загрузки) либо тянется по
# source_url (внешние пины). Модель не принимает ссылки — только данные,
# поэтому внешняя картинка скачивается и кодируется в base64.

import base64
import logging
import os
import time
import uuid

import httpx

from . import embeddings, imgproxy, local_moderation, moderation, pins, uploads
from .db import connection
from .nemotron import nemotron_enabled, nemotron_complete
from .sslctx import shared_ssl_context

log = logging.getLogger("pinly.autoreview")

# Порог: если верность модели (yes-вероятность) >= порога — скрыть пин.
THRESHOLD = float(os.environ.get("AUTOREVIEW_THRESHOLD", "0.7"))
# Локальная NSFW-модерация (int8-ONNX, offline). Порог вероятности nsfw.
LOCAL_THRESHOLD = float(os.environ.get("LOCAL_MODERATION_THRESHOLD", "0.5"))
REASON_NSFW = "offensive"

MODERATION_PROMPT = (
    "Вы — модератор пиндоски. Оцените изображение и текст по трём шкалам от 0 до 1: "
    "spam (реклама/объявление без отношения к тематике сайта, кликбейт, обман), "
    "offensive (насилие, порнография, разжигание ненависти, оскорбления), "
    "copyright (чужой водяной знак или скриншот чужого контента без переработки). "
    'Ответьте только JSON: {"spam": 0.0, "offensive": 0.0, "copyright": 0.0}. '
    "Никаких лишних слов."
)

# причина жалобы по сигналу
REASON_BY_SIGNAL = {
    "spam": "spam",
    "offensive": "offensive",
    "copyright": "copyright",
}


def autoreview_enabled() -> bool:
    # авто-модерация включена, если есть хоть один эшелон: локальный NSFW
    # классификатор (оффлайн, без ключа) ИЛИ nemotron (ключ CROWLLM_API_KEY).
    # nemotron отвечает за spam/copyright и фолбэк offensive, локальная — за
    # NSFW по картинке. Можно включить только один из них.
    return nemotron_enabled() or local_moderation.enabled()


# --- чтение картинки для модели (переиспользуется nemotron ниже) ---


def _local_image_bytes(conn, pin_id: str) -> tuple[str, bytes] | None:
    """Обложка локального пина как (mime, bytes). Внешние пины (ov-…)
    сюда не попадают — у них нет файла на диске."""
    row = pins.row_by_id(conn, pin_id)
    if row is None or not row["file"]:
        return None
    path = uploads.location(row["file"])
    if not path.exists():
        return None
    mime = uploads.media_type(row["file"])
    data = path.read_bytes()
    if not data:
        return None
    return mime, data


async def _remote_image_bytes(url: str) -> tuple[str, bytes] | None:
    """Внешняя картинка (source_url): модель не принимает ссылки, поэтому
    скачиваем и кодируем."""
    try:
        file = await imgproxy.fetch_to_cache(url)
    except Exception:
        return None
    if not file.exists():
        return None
    kind = imgproxy.kind(file)
    mime = imgproxy.media_type(kind)
    data = file.read_bytes()
    if not data:
        return None
    return mime, data


def _state_text(pin: dict) -> str:
    """Текстовая часть пина: заголовок, описание, категория, теги."""
    tags = ", ".join(pin.get("tags") or [])
    return (
        f"Название: {pin['title']}\n"
        f"Категория: {pin['category']}\n"
        f"Описание: {pin['description']}\n"
        f"Теги: {tags}"
    )


async def _decide(pin: dict, image_data: tuple[str, bytes] | None) -> dict[str, float] | None:
    """Отправить пин в nemotron-3.5-super-vl:free, вернуть сигнал -> вероятность 'да'.
    При сбое — None: авто-модерация не критична, пин публикуется.
    """
    mime, data = (image_data or (None, None))
    text = _state_text(pin)
    if image_data is not None:
        text += f"\n[изображение приложено, mime={mime}]"
    try:
        reply = await nemotron_complete(
            MODERATION_PROMPT + "\n\n" + text,
            image_bytes=data,
            mime=mime or "image/jpeg",
            temperature=0.1,
            max_tokens=256,
        )
    except Exception:
        return None
    if not reply:
        return None
    # парсим JSON-ответ модели
    try:
        import json as _json

        start = reply.find("{")
        end = reply.rfind("}") + 1
        if start < 0 or end <= start:
            return None
        scores = _json.loads(reply[start:end])
    except Exception:
        return None
    out: dict[str, float] = {}
    for name in ("spam", "offensive", "copyright"):
        try:
            out[name] = float(scores.get(name, 0.0))
        except (TypeError, ValueError):
            out[name] = 0.0
    return out


# --- применение вердикта ---


def _apply(pin_id: str, verdicts: dict[str, float]) -> None:
    """Если хотя бы один сигнал перешёл порог — скрыть пин и положить жалобу
    в очередь с пометкой auto_review. Берём самый весомый сигнал как reason.
    """
    triggered = [(s, p) for s, p in verdicts.items() if p >= THRESHOLD]
    if not triggered:
        return
    triggered.sort(key=lambda kv: -kv[1])
    signal = triggered[0][0]
    reason = REASON_BY_SIGNAL.get(signal, "offensive")
    with connection() as conn:
        conn.execute("update pins set is_hidden = 1 where id = ?", (pin_id,))
        conn.execute(
            "insert into reports (id, reporter_id, target_type, target_id, reason,"
            " status, created_at, auto_review, detail) values (?, NULL, 'pin', ?, ?,"
            " 'open', ?, 1, ?)",
            (
                str(uuid.uuid4()),
                pin_id,
                reason,
                time.time(),
                f"авто-модерация nemotron: {signal}={triggered[0][1]:.2f}",
            ),
        )


# --- локальная NSFW-модерация (int8-ONNX, offline) ---


def _local_decide(image_data: tuple[str, bytes] | None) -> float | None:
    """Вероятность nsfw локальным классификатором (только картинка). None —
    веса отсутствуют или инференс упал (тогда идём прежним nemotron-путём)."""
    if not image_data or not local_moderation.enabled():
        return None
    _mime, data = image_data
    if not data:
        return None
    try:
        probs = local_moderation.classify_image_bytes(data)
    except Exception:
        log.exception("локальная модерация не сработала")
        return None
    if not probs:
        return None
    # классификатор бинарный: ключ 'nsfw' (или второй по списку класс)
    keys = list(probs)
    nsfw_key = "nsfw" if "nsfw" in probs else (keys[1] if len(keys) > 1 else keys[0])
    return float(probs.get(nsfw_key, 0.0))


def _apply_local(pin_id: str, nsfw: float) -> None:
    """Сигнал offensive/NSFW перешёл локальный порог — скрыть пин и положить
    жалобу в очередь с пометкой auto_review (как nemotron, reason=offensive)."""
    with connection() as conn:
        conn.execute("update pins set is_hidden = 1 where id = ?", (pin_id,))
        conn.execute(
            "insert into reports (id, reporter_id, target_type, target_id, reason,"
            " status, created_at, auto_review, detail) values (?, NULL, 'pin', ?, ?,"
            " 'open', ?, 1, ?)",
            (
                str(uuid.uuid4()),
                pin_id,
                REASON_NSFW,
                time.time(),
                f"локальная модерация: nsfw={nsfw:.2f}",
            ),
        )


# --- точка входа ---


async def review_pin(pin: dict) -> None:
    """Проверить свежеопубликованный пин. Вызывается из routers/pins после
    создания и векторизации. Локальный NSFW-классификатор (если веса есть)
    дешевле и работает offline; nemotron — фолбэк для spam/copyright и когда
    локальные веса отсутствуют. Ошибки проглатываются: публикация важнее и не
    должна падать из-за модерации.
    """
    if not autoreview_enabled():
        return
    try:
        pin_id = pin["id"]
        source = pin.get("sourceUrl") or ""
        image_data: tuple[str, bytes] | None = None
        if source.startswith("http"):
            image_data = await _remote_image_bytes(source)
        else:
            with connection() as conn:
                image_data = _local_image_bytes(conn, pin_id)
        # 1) локальный офлайн-классификатор (картинка) — быстрый первый эшелон
        if image_data and image_data[1] and local_moderation.enabled():
            nsfw = _local_decide(image_data)
            if nsfw is not None and nsfw >= LOCAL_THRESHOLD:
                _apply_local(pin_id, nsfw)
                return
        # 2) nemotron: spam/offensive/copyright по картинке+тексту (если ключ)
        if nemotron_enabled():
            verdicts = await _decide(pin, image_data)
            if verdicts:
                _apply(pin_id, verdicts)
    except Exception:
        # Авто-модерация не критична: публикация не падает из-за неё, но ошибку видно в логе.
        log.exception("auto-review failed for pin %s", pin.get("id"))
