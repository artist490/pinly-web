# Клиент nemotron-3.5-super-vl:free через crowllm.com/v1 (OpenAI-совместимый API).
#
# Переменные окружения:
#   CROWLLM_API_KEY   — bearer-токен (обязателен)
#   CROWLLM_BASE_URL  — базовый URL (по умолчанию https://crowllm.com/v1)
#   CROWLLM_MODEL     — имя модели (по умолчанию nemotron-3.5-super-vl:free)
#
# Модель мультимодальная: принимает текст + картинку, возвращает текст.
# Не выдаёт эмбеддинги — используется для описания, модерации и генерации тегов.

import base64
import os

import httpx

from .sslctx import shared_ssl_context

# Env читается при каждом вызове: server.load_dotenv подгружает .env.local уже
# после импорта модуля, и константа на уровне модуля осталась бы пустой.


def _base_url() -> str:
    return os.environ.get("CROWLLM_BASE_URL", "https://crowllm.com/v1").rstrip("/")


def _model() -> str:
    return os.environ.get("CROWLLM_MODEL", "nemotron-3.5-super-vl:free")


def _api_key() -> str:
    return os.environ.get("CROWLLM_API_KEY", "")


def nemotron_enabled() -> bool:
    return bool(_api_key())


async def nemotron_complete(
    text: str,
    image_bytes: bytes | None = None,
    mime: str = "image/jpeg",
    temperature: float = 0.3,
    max_tokens: int = 512,
) -> str | None:
    """Вызов nemotron-3.5-super-vl:free. Возвращает текст ответа или None при сбое."""
    if not nemotron_enabled():
        return None

    content: list[dict] = [{"type": "text", "text": text}]
    if image_bytes is not None:
        b64 = base64.b64encode(image_bytes).decode()
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            }
        )

    try:
        async with httpx.AsyncClient(
            verify=shared_ssl_context(), timeout=30.0
        ) as client:
            res = await client.post(
                f"{_base_url()}/chat/completions",
                headers={
                    "Authorization": f"Bearer {_api_key()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": _model(),
                    "messages": [{"role": "user", "content": content}],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
            )
        if res.status_code >= 400:
            return None
        data = res.json()
        return data["choices"][0]["message"]["content"]
    except Exception:
        return None


async def nemotron_caption(image_bytes: bytes, mime: str, category: str) -> str | None:
    """Одно предложение про изображение + категория — для suggestedTitle."""
    return await nemotron_complete(
        (
            f"Категория: {category}. Опиши изображение одним коротким предложением на "
            f"русском: главные объекты и стиль. Без вступлений, только описание."
        ),
        image_bytes,
        mime,
    )


async def nemotron_tags(image_bytes: bytes, mime: str, description: str) -> str | None:
    """Теги через запятую на русском, не более 8 штук."""
    return await nemotron_complete(
        (
            f"Описание: {description}. Подбери до 8 тегов через запятую на русском, "
            f"которые лучше всего описывают изображение. Только теги, без вступлений."
        ),
        image_bytes,
        mime,
    )
