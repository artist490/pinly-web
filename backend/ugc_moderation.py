# -*- coding: utf-8 -*-
"""Единая точка локальной текстовой модерации пользовательского контента.

Пины проверяются в пайплайне обработки (processing.py, fail-closed), а
короткие пользовательские тексты — комментарии, названия досок и групп,
описания групп и сообщения чатов — прямо перед записью в БД. Здесь единая
политика:

* пустой текст и выключенная модерация пропускаются без инференса;
* отказ модели → HTTPException(422) с человекочитаемой причиной;
* любой сбой инференса — fail-open: пишем warning и пропускаем текст, чтобы
  поломка модели не ломала общение (страховка — постмодерация по жалобам).
"""

from __future__ import annotations

import logging

from fastapi import HTTPException

from . import local_text_moderation

log = logging.getLogger("pinly.ugc_moderation")


def check_text(
    text: str | None,
    urls: list[str] | tuple[str, ...] | None = None,
    *,
    prefix: str = "Текст",
) -> None:
    """Проверить пользовательский текст; при нарушении — HTTP 422.

    Вызов синхронный: три маленькие ONNX-модели на CPU, вызов лёгкий и
    вызывается как из sync-, так и из async-сервисов перед записью в БД.
    """
    value = (text or "").strip()
    if not value:
        return
    try:
        if not local_text_moderation.enabled():
            return
        assessment = local_text_moderation.assess(value, urls or None)
    except Exception:
        log.warning("text moderation failed, allowing text through", exc_info=True)
        return
    if assessment and assessment.get("verdict") == "rejected":
        raise HTTPException(
            422, local_text_moderation.rejection_message(assessment, prefix)
        )
