# -*- coding: utf-8 -*-
"""Внутренний API векторов: POST /api/embeddings/text, POST /api/embeddings/image.

Нужен Node-стороне (src/lib/server/providers/embeddings.ts, scripts/embed-client.mjs):
сама она ruCLIP не считает, а ходит сюда. Наружу этот префикс не проксируется
(его нет в BACKEND_PREFIXES в next.config.ts), и всё равно проверяется адрес:
запрос обязан прийти с loopback, иначе 403. Если задан PINLY_EMBED_TOKEN,
дополнительно требуется заголовок x-pinly-embed — на случай запуска в контейнере,
где Next и FastAPI живут в разных сетях.

Ответ всегда нормированный вектор: рантайм (int8 или fp32) внутри, наружу
контракт один.
"""

import os

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from .. import embeddings, ratelimit

router = APIRouter()

# testclient — host, который подставляет fastapi TestClient: тесты гоняют
# те же обработчики, что и Node, поэтому guard должен их пропускать.
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
MAX_TEXTS = 128
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def _guard(request: Request) -> None:
    token = os.environ.get("PINLY_EMBED_TOKEN", "").strip()
    if token:
        if request.headers.get("x-pinly-embed") != token:
            raise HTTPException(403, "embeddings: неверный внутренний токен")
        return
    host = request.client.host if request.client else ""
    if host not in LOOPBACK:
        raise HTTPException(403, "embeddings: только с этой машины")


def _info() -> dict:
    return {"model": embeddings.embed_model(), "dim": embeddings.embed_dimensions()}


@router.get("/api/embeddings/status")
def embeddings_status(request: Request) -> dict:
    _guard(request)
    return embeddings.embeddings_status()


class TextRequest(BaseModel):
    texts: list[str] = Field(default_factory=list)


@router.post("/api/embeddings/text")
async def embeddings_text(payload: TextRequest, request: Request) -> dict:
    _guard(request)
    ratelimit.rate_limit(request, "embeddings", limit=600, window_s=60)
    texts = [t for t in (payload.texts or []) if isinstance(t, str)]
    if not texts:
        return {**_info(), "vectors": []}
    if len(texts) > MAX_TEXTS:
        raise HTTPException(413, f"слишком много текстов за раз (max {MAX_TEXTS})")
    if not embeddings.embeddings_enabled():
        raise HTTPException(503, "векторы недоступны: нет весов локальной модели")
    vectors = await embeddings.embed_texts(texts)
    if vectors is None:
        raise HTTPException(503, "векторы недоступны")
    return {**_info(), "vectors": vectors}


class IndexPinsRequest(BaseModel):
    pins: list[dict] = Field(default_factory=list)


@router.post("/api/embeddings/index-pins")
async def embeddings_index_pins(payload: IndexPinsRequest, request: Request) -> dict:
    """Доиндексация карточек из ленты (внешние пины: ov-…, wh-…, wpp-…).

    Внутренний маршрут: только с этой машины, как и остальные /api/embeddings/*.
    Вызывается Node-стороной в фоне после сборки страницы ленты; повторный
    вызов для уже проиндексированного пина ничего не делает.
    """
    _guard(request)
    ratelimit.rate_limit(request, "embeddings-index", limit=120, window_s=60)
    if not embeddings.embeddings_enabled():
        raise HTTPException(503, "векторы недоступны: нет весов локальной модели")
    pins = [p for p in (payload.pins or []) if isinstance(p, dict) and p.get("id")][:40]
    if not pins:
        return {**_info(), "text": 0, "image": 0}
    result = await embeddings.index_pins(pins)
    return {**_info(), **result}


@router.post("/api/embeddings/image")
async def embeddings_image(request: Request, file: UploadFile = File(...)) -> dict:
    _guard(request)
    ratelimit.rate_limit(request, "embeddings-image", limit=120, window_s=60)
    if not embeddings.embeddings_enabled():
        raise HTTPException(503, "векторы недоступны: нет весов локальной модели")
    data = await file.read()
    if not data:
        raise HTTPException(400, "пустой файл")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "картинка больше 8 МБ")
    try:
        vector = await embeddings.embed_image(data)
    except Exception as exc:  # noqa: BLE001 — битый файл не должен ронять процесс
        raise HTTPException(400, f"не удалось разобрать картинку: {str(exc)[:120]}") from exc
    if vector is None:
        raise HTTPException(503, "векторы недоступны")
    return {**_info(), "vector": vector}
