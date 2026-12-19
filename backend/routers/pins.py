# Маршруты пинов: /api/pins*, /api/uploads/*, /api/user-pins, /api/saves-count.

import asyncio
import json
import sqlite3

from anyio import to_thread
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse

from .. import (
    boards,
    erasure,
    jobs,
    local_text_moderation,
    pagereader,
    pins,
    processing,
    ratelimit,
    uploads,
)
from ..db import connection
from ..deps import current_user, is_admin_email, optional_user
from ..schemas import PinFromUrlBody, PinUpdateBody

router = APIRouter()

IMMUTABLE_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    # содержимое загружает пользователь: запретить браузеру
    # угадывать тип и исполнять его как HTML/SVG
    "X-Content-Type-Options": "nosniff",
}


def _fresh_pin(pin_id: str, fallback: dict) -> dict:
    """Карточка заново из базы после постановки process_pin: в inline-режиме
    (тесты) задача уже отработала к этому моменту, и ответ обязан нести
    итоговый статус, а не снимок на момент создания."""
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        return pins.pin_json(conn, row) if row is not None else fallback


def declared_sizes(raw: str, count: int) -> list[dict]:
    """Размеры, которые прислал браузер, по порядку файлов.

    Это подсказка, а не истина: битую форму, лишние или недостающие элементы
    сервер молча превращает в нули, а для видео размеры всё равно берёт ffprobe.
    """
    try:
        parsed = json.loads(raw or "[]")
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    sizes: list[dict] = []
    for item in parsed[:count]:
        if not isinstance(item, dict):
            sizes.append({})
            continue
        try:
            sizes.append(
                {"width": int(item.get("width") or 0), "height": int(item.get("height") or 0)}
            )
        except (TypeError, ValueError):
            sizes.append({})
    return sizes


@router.post("/api/pins")
async def pins_create(
    request: Request,
    file: UploadFile | None = File(None),
    files: list[UploadFile] = File(default=[]),
    title: str = Form(""),
    description: str = Form(""),
    category: str = Form(""),
    tags: str = Form(""),
    width: int = Form(800),
    height: int = Form(1200),
    sizes: str = Form(""),
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    """Создать пин: один файл — как раньше, несколько — перелистываемые слайды,
    и среди них может быть видео.

    Поле `file` осталось на месте: старые клиенты шлют именно его, и ответ для
    них не меняется. `files` рядом — порядок слайдов = порядок частей формы.
    Файл читается частями в файл: видео на 60 МБ не должно ложиться в память
    единственного воркера.
    """
    ratelimit.rate_limit(request, "pin", limit=30, window_s=3600.0)
    chosen = [item for item in files if item is not None and item.filename] or (
        [file] if file is not None and file.filename else []
    )
    if not chosen:
        # тот же 422, что давала валидация FastAPI, когда file был обязателен
        raise HTTPException(422, "file required")
    # сохраняем по одному с накоплением: если n-й файл отклонён (битый,
    # слишком большой), уже записанные не должны остаться сиротами на диске
    names: list[str] = []
    try:
        for item in chosen:
            names.append(await uploads.save_upload(item))
        per_file = declared_sizes(sizes, len(names)) or [{"width": width, "height": height}]
        # ffprobe и ffmpeg — внешние процессы на доли секунды: в единственном
        # воркере они встали бы поперёк всех остальных запросов, поэтому уводим
        # сборку пина в поток.
        pin = await to_thread.run_sync(
            lambda: pins.create_media(user["id"], names, per_file, title, description, category, tags)
        )
    except Exception:
        # пин не завёлся — файлы не должны остаться сиротами на диске
        for name in names:
            uploads.discard(name)
        raise
    # отложенная публикация: один проход process_pin в очереди (jobs.py) —
    # цензура локальной моделью, затем векторизация; внешних сервисов в
    # цепочке нет. Пин до вердикта невидим всем, кроме владельца.
    if pins.processing_enabled():
        await jobs.enqueue("process_pin", {"pinId": pin["id"]})
        pin = _fresh_pin(pin["id"], pin)
    return {"pin": pin}


# статический путь раньше /api/pins/{pin_id}: иначе from-url съедается как id
@router.post("/api/pins/from-url")
async def pins_create_from_url(
    body: PinFromUrlBody, request: Request, user: sqlite3.Row = Depends(current_user)
) -> dict:
    ratelimit.rate_limit(request, "pin", limit=30, window_s=3600.0)
    page_url = body.page_url.strip()
    page_meta: dict | None = None
    if page_url:
        # Читаем только публичную https-страницу через SSRF-безопасный
        # fetching; nopin/no image придут HTTPException-ом от pagereader.
        page_meta = await pagereader.read_page(page_url)
        if local_text_moderation.enabled():
            parts = [
                part.strip()
                for part in (
                    body.title,
                    body.description,
                    page_meta.get("title") or "",
                    page_meta.get("description") or "",
                )
                if part and part.strip()
            ]
            text = ". ".join(parts)
            urls = [page_url, str(page_meta.get("image_url") or "")]
            try:
                assessment = await asyncio.to_thread(local_text_moderation.assess, text, urls)
            except Exception:
                raise HTTPException(503, "moderation unavailable")
            if assessment.get("verdict") == "rejected":
                raise HTTPException(422, local_text_moderation.rejection_message(assessment))
    pin, duplicate = pins.create_from_url(user["id"], body, page_meta=page_meta)
    if not duplicate and pins.processing_enabled():
        await jobs.enqueue("process_pin", {"pinId": pin["id"]})
        pin = _fresh_pin(pin["id"], pin)
    return {"pin": pin, "duplicate": duplicate}


@router.get("/api/my-pins")
def my_pins_list(
    status: str | None = None, limit: int = 50, user: sqlite3.Row = Depends(current_user)
) -> dict:
    """Свои пины в любом статусе — профиль владельца и его счётчики.
    Публичная лента и чужой профиль сюда не ходят: там только published."""
    page = min(max(limit, 1), 100)
    wanted = status if status in pins.PIN_STATUSES else None
    with connection() as conn:
        rows = pins.pins_of_user_any(conn, user["id"], page, wanted)
        cards = pins.cards(conn, rows)
        for card, row in zip(cards, rows):
            if pins.status_of(row) != "published":
                card["processing"] = processing.status_payload(conn, row["id"])
    return {"pins": cards}


def _own_processing(pin_id: str, user: sqlite3.Row) -> dict:
    """Трекер обработки и сама карточка — строго владельцу; чужой или
    отсутствующий пин одинаково 404, существование чужих не подтверждаем."""
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None or row["user_id"] != user["id"]:
            raise HTTPException(404, "pin not found")
        payload = processing.status_payload(conn, pin_id)
        return {"pin": pins.pin_json(conn, row), **(payload or {})}


@router.get("/api/pins/{pin_id}/processing")
def pin_processing(pin_id: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    return _own_processing(pin_id, user)


@router.post("/api/pins/{pin_id}/retry-processing")
async def pin_retry_processing(pin_id: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Повторный проход после failed: шаги с нуля, статус снова processing."""
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None or row["user_id"] != user["id"]:
            raise HTTPException(404, "pin not found")
        if pins.status_of(row) != "failed":
            raise HTTPException(409, "pin is not failed")
        conn.execute(
            "update pins set status = 'processing', processing_error = '' where id = ?",
            (pin_id,),
        )
        pins.reset_processing_steps(conn, pin_id)
    await jobs.enqueue("process_pin", {"pinId": pin_id})
    return _own_processing(pin_id, user)


@router.get("/api/uploads/{name}")
def uploads_get(
    name: str, user: sqlite3.Row | None = Depends(optional_user)
) -> FileResponse:
    """Отдать файл хранилища.

    Диапазон по байтам нужен видео: без `Range` плеер не умеет перемотку, а
    Safari отказывается играть ролик вовсе. Разбирает его сама Starlette
    (FileResponse): валидный кусок → 206, неудовлетворительный → 416, битый
    заголовок → 400. Свою парилку диапазона выводим только вместе с Accept-Ranges.
    """
    if not uploads.FILENAME_RE.match(name) or not uploads.exists(name):
        raise HTTPException(404, "not found")
    # гейт видимости: файл неопубликованного или скрытого пина отдаётся
    # только его владельцу или админу. Файлы без пина (аватар, медиатека)
    # публичны как прежде; видимые опубликованные — тоже.
    with connection() as conn:
        owner_pin = pins.pin_by_filename(conn, name)
    if owner_pin is not None and (
        owner_pin["status"] != "published" or owner_pin["is_hidden"]
    ):
        allowed = user is not None and (
            user["id"] == owner_pin["user_id"] or is_admin_email(user["email"])
        )
        if not allowed:
            raise HTTPException(404, "not found")
    return FileResponse(
        uploads.location(name),
        media_type=uploads.media_type(name),
        headers={**IMMUTABLE_HEADERS, "Content-Disposition": f'inline; filename="{name}"'},
    )


@router.get("/api/user-pins")
async def user_pins_list(
    request: Request, category: str | None = None, q: str | None = None, limit: int = 6
) -> dict:
    page = min(max(limit, 1), 20)
    if q:
        # q запускает полный скан пинов (см. search_user_pins): без лимита
        # неавторизованный клиент крутит его в цикле и сжигает CPU.
        ratelimit.rate_limit(request, "userpins", limit=120, window_s=60.0)
        base = pins.search_user_pins(q, page)
        remaining = page - len(base)
        if remaining <= 0:
            # точных совпадений уже страница: провайдера не зовём вовсе
            return {"pins": base}
        # дальше — смысловые добивкой. Каждый смысловой запрос — платный
        # вызов эмбеддера, поэтому лимит частоты; результаты кэшируются
        # по тексту, повторный поиск бесплатен
        ratelimit.rate_limit(request, "semsearch", limit=60, window_s=60.0)
        extra = await pins.semantic_search(
            q, limit=remaining, exclude_ids=[p["id"] for p in base]
        )
        return {"pins": base + extra}
    return {"pins": pins.recent_user_pins(category, page)}


@router.get("/api/saves-count")
def saves_count(ids: str = "") -> dict:
    """Счётчик сохранений для произвольных пинов (нужен Node-версии
    для SSR страниц Openverse/моков)."""
    wanted = [pin_id.strip() for pin_id in ids.split(",")[:50] if pin_id.strip()]
    return {"counts": boards.save_counts(wanted)}


@router.patch("/api/pins/{pin_id}")
async def pins_update(
    pin_id: str, body: PinUpdateBody, user: sqlite3.Row = Depends(current_user)
) -> dict:
    pin = pins.update(user["id"], pin_id, body)
    # правка возвращает пин в обработку (см. pins.update): повторный проход
    # цензуры и векторизации, обхода «дописал после публикации» нет
    if pins.processing_enabled():
        await jobs.enqueue("process_pin", {"pinId": pin_id})
        pin = _fresh_pin(pin_id, pin)
    return {"pin": pin}


@router.delete("/api/pins/{pin_id}")
def pins_delete(pin_id: str, user: sqlite3.Row = Depends(current_user)) -> Response:
    erasure.erase_pin(pins.deletable(user["id"], pin_id))
    return Response(status_code=204)
