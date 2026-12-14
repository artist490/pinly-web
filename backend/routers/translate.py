# -*- coding: utf-8 -*-
"""Внутренний API переводчика: POST /api/translate.

Схема защиты — как у /api/embeddings (backend/routers/embeddings.py):
наружу префикс не проксируется (его нет в BACKEND_PREFIXES next.config.ts),
запросы только с loopback, при заданном PINLY_EMBED_TOKEN — ещё и по
заголовку x-pinly-embed (на случай разнесённых контейнеров).

roundtrip=true добавляет обратный перевод и косинус с оригиналом по ruCLIP:
это гейт качества. feed шлёт запрос наружу (Openverse/Commons) только когда
перевод надёжен — сомнительный перевод внешнему API хуже, чем его отсутствие.
"""

import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import ratelimit, translate

router = APIRouter()

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
MAX_TEXT = 512  # запрос или подпись: длиннее — это уже документ, не запрос


def _guard(request: Request) -> None:
    token = os.environ.get("PINLY_EMBED_TOKEN", "").strip()
    if token:
        if request.headers.get("x-pinly-embed") != token:
            raise HTTPException(403, "translate: неверный внутренний токен")
        return
    host = request.client.host if request.client else ""
    if host not in LOOPBACK:
        raise HTTPException(403, "translate: только с этой машины")


class TranslateRequest(BaseModel):
    text: str = ""
    target: str | None = None  # "en" | "ru" | None — по письменности текста
    roundtrip: bool = False


@router.post("/api/translate")
def translate_text(payload: TranslateRequest, request: Request) -> dict:
    _guard(request)
    ratelimit.rate_limit(request, "translate", limit=300, window_s=60)
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(400, "пустой текст")
    if len(text) > MAX_TEXT:
        raise HTTPException(413, f"текст длиннее {MAX_TEXT} символов")
    if payload.target not in (None, "en", "ru"):
        raise HTTPException(400, "target: en или ru")
    if not translate.enabled():
        raise HTTPException(503, "переводчик недоступен: нет весов OPUS-MT-tiny")

    if payload.roundtrip:
        translated, cosine = translate.roundtrip(text)
        return {"translated": translated, "roundtripCosine": cosine}
    return {"translated": translate.translate(text, payload.target)}
