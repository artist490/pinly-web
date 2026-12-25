# Пины пользователей: таблица pins и её артефакты (файл картинки + вектор).
#
# id вида "up-<uuid hex>"; файлы в web/.data/uploads/<uuid>.<ext>, имя
# генерирует сервер. Лайки (likes) и сохранения (board_pins) — общие таблицы
# со всеми пинами, работают по строковому pin_id, каскад по ним — в erasure.py.
#
# Node-версия сайта (lib/feed.ts) подтягивает свежие загрузки и детали пинов
# через GET /api/user-pins и GET /api/pin/{id} — поэтому они публичные и без
# авторизации.

import json
import logging
import os
import sqlite3
import time
import urllib.parse
import uuid

from fastapi import HTTPException

from . import accounts, boards, duplicates, likes, slides, uploads, video
from .db import connection

log = logging.getLogger("pinly.pins")
from .embeddings import (
    center_vector,
    cosine,
    embed_image,
    embed_texts,
    embeddings_enabled,
    pin_image_bytes,
    pin_text,
    store as vector_store,
)
from .images import is_allowed_img_host
from .schemas import PinFromUrlBody, PinUpdateBody


# Отложенная публикация (docs/pin-processing-plan.md): новый пин рождается
# в processing и становится виден только после шагов обработки. Флаг —
# аварийный откат: при PINLY_PROCESSING_ENABLED=0 пины сразу published
# и пайплайн не ставится (колонки мигранта при этом остаются).
def processing_enabled() -> bool:
    return os.environ.get("PINLY_PROCESSING_ENABLED", "") != "0"


PIN_STATUSES = ("processing", "published", "rejected", "needs_review", "failed")


def status_of(row: sqlite3.Row) -> str:
    """Статус пина; строки до миграции 0008 читаются как published."""
    if "status" in row.keys() and row["status"] in PIN_STATUSES:
        return row["status"]
    return "published"


def init_processing_steps(conn: sqlite3.Connection, pin_id: str) -> None:
    """Шаги обработки свежего пина. prepare уже выполнен синхронно при
    сохранении файла (нормализация/постер), поэтому сразу done."""
    if not processing_enabled():
        return
    now = time.time()
    conn.executemany(
        "insert or replace into pin_processing_steps"
        " (pin_id, step, status, started_at, finished_at) values (?, ?, ?, ?, ?)",
        [
            (pin_id, "prepare", "done", now, now),
            (pin_id, "moderation_local", "queued", None, None),
            (pin_id, "moderation_text", "queued", None, None),
            (pin_id, "ocr", "queued", None, None),
            (pin_id, "tags", "queued", None, None),
            (pin_id, "translate", "queued", None, None),
            (pin_id, "alt", "queued", None, None),
            (pin_id, "duplicates", "queued", None, None),
            (pin_id, "embeddings", "queued", None, None),
        ],
    )


def reset_processing_steps(conn: sqlite3.Connection, pin_id: str) -> None:
    """Сбросить шаги на новом проходе (правка пина, retry после failed)."""
    conn.execute("delete from pin_processing_steps where pin_id = ?", (pin_id,))
    init_processing_steps(conn, pin_id)


def pin_json(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    """Карточка одного пина: профиль автора и оба счётчика."""
    return build_cards(conn, [row])[0]


def cards(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    """Карточки списком. Профили и счётчики снимаются одним запросом на всю
    выборку: по три запроса на карточку превращали ленту из 20 пинов в 61."""
    return build_cards(conn, list(rows))


def build_cards(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    """Сборка карточек: e-mail наружу не отдаём (локальная часть адреса —
    персональные данные, а страница пина доступна без авторизации)."""
    if not rows:
        return []

    pin_ids = [row["id"] for row in rows]
    users = accounts.users_by_ids(conn, sorted({row["user_id"] for row in rows}))
    like_counts = likes.count_map(conn, pin_ids)
    save_counts = boards.save_count_map(conn, pin_ids)
    slides_map = slides.json_map(conn, pin_ids)

    result: list[dict] = []
    for row in rows:
        user = users.get(row["user_id"])
        author = (user["display_name"] or "").strip() if user else ""
        if not author:
            author = "Пользователь"
        keys = row.keys()
        # пин может держать картинку локально (uploads) или на внешнем хостинге
        if "source_url" in keys and row["source_url"]:
            source = row["source_url"]
        else:
            source = uploads.public_url(row["file"])
        card = {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            # alt-описание картинки от ИИ (миграция 0003); клиенты
            # подставляют его в alt/accessibilityLabel, при пустом — название
            "alt": (row["alt"] if "alt" in row.keys() else "") or "",
            "category": row["category"],
            "tags": json.loads(row["tags"]),
            "author": author,
            "authorAvatar": user["avatar_url"] if user else None,
            "userId": row["user_id"],
            "width": row["width"],
            "height": row["height"],
            "seed": row["id"],
            "likes": like_counts[row["id"]],
            "saves": save_counts[row["id"]],
            "sourceUrl": source,
            "status": status_of(row),
            "publishedAt": (
                int(row["published_at"] * 1000)
                if "published_at" in row.keys() and row["published_at"]
                else None
            ),
            # пустой массив = пин без носителей (внешний, созданный до
            # функции слайдов): клиент тогда живёт на sourceUrl
            "slides": slides_map.get(row["id"], []),
        }
        # Авто-перевод названия/описания на русский (шаг translate): оригинал
        # остаётся в title/description, клиент показывает перевод с пометкой.
        if "title_ru" in keys and row["title_ru"]:
            card["titleTranslated"] = row["title_ru"]
        if "description_ru" in keys and row["description_ru"]:
            card["descriptionTranslated"] = row["description_ru"]
        # Атрибуция «Сохранить по ссылке»: только у пинов, у которых есть
        # канонический адрес/лицензия. Старые загрузки не получают лишних полей.
        if "license" in keys and row["license"]:
            card["license"] = row["license"]
        if "license_url" in keys and row["license_url"]:
            card["licenseUrl"] = row["license_url"]
        if "canonical_url" in keys and row["canonical_url"]:
            page_url = row["canonical_url"]
            card["pageUrl"] = page_url
            host = urllib.parse.urlsplit(page_url).hostname or ""
            if host:
                card["provider"] = host.removeprefix("www.")
        result.append(card)
    return result


def row_by_id(conn: sqlite3.Connection, pin_id: str) -> sqlite3.Row | None:
    return conn.execute("select * from pins where id = ?", (pin_id,)).fetchone()


def visible_clause(alias: str = "") -> str:
    """Публично виден только опубликованный и не скрытый модерацией пин.
    Обрабатывающийся/отклонённый пин не существует ни в одной выборке:
    страница отдаёт 404, лента и поиск его не показывают. Исключение —
    владелец (get_user_pin с viewer_id), ему виден статус своего пина."""
    prefix = f"{alias}." if alias else ""
    return (
        f"({prefix}status = 'published' "
        f"and ({prefix}is_hidden = 0 or {prefix}is_hidden is null))"
    )


def owner_id(pin_id: str) -> str | None:
    """Чей это пин; None — пин внешний (ov-…, wc-…), владельца нет."""
    with connection() as conn:
        return owner_id_of(conn, pin_id)


def owner_id_of(conn: sqlite3.Connection, pin_id: str) -> str | None:
    row = conn.execute("select user_id from pins where id = ?", (pin_id,)).fetchone()
    return row["user_id"] if row else None


def count_of_user(conn: sqlite3.Connection, user_id: str) -> int:
    return conn.execute(
        "select count(*) as c from pins where user_id = ?", (user_id,)
    ).fetchone()["c"]


def get_user_pin(pin_id: str, viewer_id: str | None = None) -> dict | None:
    if not pin_id.startswith("up-"):
        return None
    with connection() as conn:
        row = row_by_id(conn, pin_id)
        if row is None:
            return None
        if status_of(row) == "published" and not row["is_hidden"]:
            return pin_json(conn, row)
        # владелец видит свой пин при любой невидимости публично: обработка,
        # отклонение, ручное скрытие — превью страницы, трекер обработки и
        # апелляцию без неё не показать
        if viewer_id and row["user_id"] == viewer_id:
            return pin_json(conn, row)
        return None


def recent_user_pins(category: str | None = None, limit: int = 6) -> list[dict]:
    with connection() as conn:
        if category:
            rows = conn.execute(
                f"select * from pins where category = ? and {visible_clause()} "
                "order by created_at desc limit ?",
                (category, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"select * from pins where {visible_clause()} order by created_at desc limit ?",
                (limit,),
            ).fetchall()
        return cards(conn, rows)


def search_user_pins(q: str, limit: int = 4) -> list[dict]:
    """Поиск по подстроке в названии, описании, тегах и категории.

    Регистр сравнивает Python, а не SQL: lower() в SQLite понимает только
    ASCII, и запрос «уютная спальня» не находил «Уютная спальня» (для тегов
    эта же причина описана в pins_by_tag). LIKE '%…%' всё равно полный скан,
    так что Python-фильтр не дороже."""
    query = (q or "").strip().lower()
    if not query:
        return []
    with connection() as conn:
        rows = conn.execute(
            f"select * from pins where {visible_clause()} order by created_at desc"
        ).fetchall()
        found = [
            row
            for row in rows
            if query in row["title"].lower()
            or query in row["description"].lower()
            or query in (row["title_ru"] if "title_ru" in row.keys() else "").lower()
            or query in (row["description_ru"] if "description_ru" in row.keys() else "").lower()
            or query in (row["ocr_text"] if "ocr_text" in row.keys() else "").lower()
            or query in (row["alt"] if "alt" in row.keys() else "").lower()
            or query in row["tags"].lower()
            or query in row["category"].lower()
        ]
        return cards(conn, found[:limit])


def pins_by_tag(tag: str, limit: int = 60) -> list[dict]:
    """Пины с точным тегом (без учёта регистра): у страницы тега своё
    назначение, в отличие от поиска по подстроке в search_user_pins.

    Регистр сравнивает Python, а не SQL: lower() в SQLite понимает только
    ASCII, и «Кошки» с «кошки» не сошлись бы.
    """
    clean = (tag or "").strip().lstrip("#")
    if not clean:
        return []
    wanted = clean.lower()
    with connection() as conn:
        rows = conn.execute(
            f"select distinct p.* from pins p join json_each(p.tags) t "
            f"where {visible_clause('p')} order by p.created_at desc"
        ).fetchall()
        found = [
            row
            for row in rows
            if any(t.lower() == wanted for t in json.loads(row["tags"]))
        ]
        return cards(conn, found[:limit])


_POPULAR_TAGS_TTL_S = 300.0
_popular_tags_cache: dict[int, tuple[float, list[dict]]] = {}


def popular_tags(limit: int = 12) -> list[dict]:
    """Самые частые теги по всем пинам — «тренды» для главной и поиск.

    Группировка тоже в Python: SQL-группировка по lower() склеила бы
    только латиницу, а кириллические дубли разъехались бы."""
    # Агрегация идёт по всем пинам и json_each(tags) — на каждый заход главной
    # это лишний полный проход. Тренды меняются медленно: кешируем на 5 минут.
    cached = _popular_tags_cache.get(limit)
    if cached and time.time() - cached[0] < _POPULAR_TAGS_TTL_S:
        return cached[1]
    with connection() as conn:
        rows = conn.execute(
            "select t.value as tag, count(*) as c "
            "from pins p join json_each(p.tags) t group by t.value"
        ).fetchall()
    merged: dict[str, int] = {}
    for row in rows:
        key = row["tag"].lower()
        merged[key] = merged.get(key, 0) + row["c"]
    best = sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    result = [{"tag": tag, "count": count} for tag, count in best]
    _popular_tags_cache[limit] = (time.time(), result)
    return result


def pins_of_user(conn: sqlite3.Connection, user_id: str, limit: int | None = None) -> list[sqlite3.Row]:
    """Публично видимые пины автора (профиль) либо первые `limit`.

    Потолок нужен серверному рендеру профиля: без него страница мастера с
    тысячей загрузок отдаёт тысячу карточек в HTML. Стирание аккаунта ходит
    сюда без фильтра видимости — через pins_of_user_any.
    """
    query = f"select * from pins where user_id = ? and {visible_clause()} order by created_at desc"
    args: list = [user_id]
    if limit is not None:
        query += " limit ?"
        args.append(limit)
    return conn.execute(query, args).fetchall()


def pins_of_user_any(
    conn: sqlite3.Connection,
    user_id: str,
    limit: int | None = None,
    status: str | None = None,
) -> list[sqlite3.Row]:
    """Свои пины в любом статусе — только для профиля владельца (/api/my-pins).
    Публичные выборки ходят через pins_of_user и видят лишь published."""
    query = "select * from pins where user_id = ?"
    args: list = [user_id]
    if status in PIN_STATUSES:
        query += " and status = ?"
        args.append(status)
    query += " order by created_at desc"
    if limit is not None:
        query += " limit ?"
        args.append(limit)
    return conn.execute(query, args).fetchall()


def pin_by_filename(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """Пин по имени файла на диске (обложка или носитель): нужен гейту
    /api/uploads, чтобы файл скрытого или неопубликованного пина не
    отдавался гостям. Файлы без пина (аватар, медиатека) сюда не попадают — None."""
    row = conn.execute(
        "select id as pin_id, user_id, status, is_hidden from pins where file = ? limit 1",
        (name,),
    ).fetchone()
    if row is not None:
        return row
    return conn.execute(
        "select p.id as pin_id, p.user_id, p.status, p.is_hidden from pins p "
        "join pin_slides s on s.pin_id = p.id "
        "where s.file = ? or s.poster = ? limit 1",
        (name, name),
    ).fetchone()


MAX_TAGS = 8
MAX_TAG_LEN = 40


def clean_tags(raw: str | list[str]) -> list[str]:
    """Нормализовать теги: убрать пробелы и «#», обрезать длину и число.

    Принимает и строку из формы (через запятую), и список из PATCH — у
    создания и правки пина должны быть одни и те же правила.
    """
    items = raw if isinstance(raw, (list, tuple)) else (raw or "").split(",")
    tags: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        tag = item.strip().lstrip("#").strip()[:MAX_TAG_LEN]
        if tag:
            tags.append(tag)
    return tags[:MAX_TAGS]


def create_media(
    user_id: str,
    names: list[str],
    sizes: list[dict] | None,
    title: str,
    description: str,
    category: str,
    tags: str,
) -> dict:
    """Завести пин из уже сохранённых файлов: один — обычный, несколько —
    перелистываемые слайды, и среди них может быть видео.

    Тип каждого файла уже определён по сигнатуре байтов (это делает сохранение),
    поэтому «видео» здесь — факт о содержимом, а не о том, что прислал браузер.
    Для видео добавляются два серверных артефакта: размеры и длительность из
    ffprobe и постер из ffmpeg — обложка пина обязана оставаться картинкой,
    иначе og:image, сетка и превью в мессенджере видят пустоту.
    """
    if not names:
        raise HTTPException(400, "file required")
    if len(names) > uploads.MAX_SLIDES_PER_PIN:
        raise HTTPException(400, f"too many slides (max {uploads.MAX_SLIDES_PER_PIN})")

    items: list[dict] = []
    for index, name in enumerate(names):
        declared = (sizes or [])[index] if sizes and index < len(sizes) else {}
        item = {
            "kind": "video" if uploads.is_video(name) else "image",
            "file": name,
            "width": int(declared.get("width") or 0),
            "height": int(declared.get("height") or 0),
            "durationMs": 0,
            "poster": "",
        }
        if item["kind"] == "video":
            probed = video.probe(name)
            item["width"] = probed.get("width") or item["width"]
            item["height"] = probed.get("height") or item["height"]
            item["durationMs"] = probed.get("durationMs") or 0
            item["poster"] = video.make_poster(name) or ""
        items.append(item)

    cover = items[0]
    # обложка — картинка: у видео это постер, а если ffmpeg на машине нет, то
    # сам файл; карточка тогда всё равно берёт кадр из slides[0]
    cover_file = cover["poster"] or cover["file"]
    # pHash обложки для поиска почти-дубликатов (шаг duplicates): ошибка
    # хэширования не должна ломать загрузку — тогда phash остаётся пустым.
    phash = ""
    try:
        phash = duplicates.perceptual_hash_bytes(uploads.location(cover_file).read_bytes())
    except Exception:
        phash = ""

    pin_id = f"up-{uuid.uuid4().hex}"
    now = time.time()
    gated = processing_enabled()
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, description, category, tags, width, height, file, status, published_at, created_at, phash) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pin_id,
                user_id,
                (title.strip() or "Без названия")[:120],
                description.strip()[:2000],
                category.strip()[:40],
                json.dumps(clean_tags(tags), ensure_ascii=False),
                max(1, min(cover["width"] or 800, 20000)),
                max(1, min(cover["height"] or 1200, 20000)),
                cover_file,
                "processing" if gated else "published",
                None if gated else now,
                now,
                phash,
            ),
        )
        init_processing_steps(conn, pin_id)
        slides.add(conn, pin_id, items)
        row = row_by_id(conn, pin_id)
        pin = pin_json(conn, row)
    return pin


def _safe_page_url(raw: str) -> str:
    """Канонический адрес страницы для атрибуции: только http(s) и без
    управляющих схем вроде javascript:/data: (попадает в href и JSON-LD)."""
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw.strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))[:1000]


def create_from_url(
    user_id: str, body: PinFromUrlBody, page_meta: dict | None = None
) -> tuple[dict, bool]:
    """Пин из ссылки: с локальной картинкой в uploads и атрибуцией страницы.

    page_meta приходит от backend/pagereader.py для «Сохранить по ссылке»;
    если в нём есть уже скачанные байты картинки (image_bytes), сохраняем её
    к себе и обнуляем source_url — карточка раздаётся с /api/uploads и не
    зависит от чужого хостинга. Без байтов (старые вызовы и тесты) остаётся
    прежний путь с внешним source_url и allowlist хостов.

    Возвращает (карточка, признак дубля).
    """
    page_url = ""
    license_text = ""
    license_url = ""
    fetch_status = ""
    fetched_at: float | None = None
    phash = ""
    image_bytes: bytes | None = None
    if page_meta is not None:
        url = (page_meta.get("image_url") or "").strip()
        title = body.title.strip() or (page_meta.get("title") or "").strip() or "Без названия"
        description = body.description.strip() or (page_meta.get("description") or "").strip()
        width = body.width if body.width > 0 else int(page_meta.get("width") or 800)
        height = body.height if body.height > 0 else int(page_meta.get("height") or 1000)
        page_url = _safe_page_url(
            str(page_meta.get("canonical_url") or page_meta.get("page_url") or body.page_url or "")
        )
        license_text = (page_meta.get("license") or "").strip()[:60]
        license_url = _safe_page_url(str(page_meta.get("license_url") or ""))[:500]
        fetch_status = (page_meta.get("fetch_status") or "ok")[:40]
        fetched_at = page_meta.get("fetched_at")
        if not isinstance(fetched_at, (int, float)):
            fetched_at = time.time()
        phash = (page_meta.get("phash") or "").strip()[:32]
        raw_image = page_meta.get("image_bytes")
        if isinstance(raw_image, (bytes, bytearray)) and raw_image:
            image_bytes = bytes(raw_image)
    else:
        url = body.source_url.strip()
        title = body.title.strip() or "Без названия"
        description = body.description.strip()
        width = body.width if body.width > 0 else 800
        height = body.height if body.height > 0 else 1000
        page_url = _safe_page_url(body.page_url.strip())
    if not url.startswith("https://"):
        raise HTTPException(400, "url must be https")
    # гнилые скобки («https://[1.2.3.4]/x») — urlsplit бросает ValueError:
    # ловим раньше, чем он станет 500
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        raise HTTPException(400, "bad url")
    # скачанная через SSRF-безопасный fetching картинка уже проверена по
    # адресу, лимиту и Content-Type; allowlist нужен только для внешнего
    # source_url, который раздаётся через прокси /api/img
    if image_bytes is None and not is_allowed_img_host(host):
        raise HTTPException(400, "host not allowed")

    pin_id = f"up-{uuid.uuid4().hex}"
    gated = processing_enabled()
    now = time.time()
    title = (title.strip() or "Без названия")[:120]
    description = description.strip()[:2000]
    category = body.category.strip()[:40]
    tags_json = json.dumps(clean_tags(body.tags), ensure_ascii=False)
    width = max(1, min(width, 20000))
    height = max(1, min(height, 20000))
    local_file = ""
    try:
        with connection() as conn:
            existing = None
            if page_url:
                existing = conn.execute(
                    "select * from pins where user_id = ? and canonical_url = ? limit 1",
                    (user_id, page_url),
                ).fetchone()
            if existing is None and phash:
                existing = conn.execute(
                    "select * from pins where user_id = ? and phash = ? limit 1",
                    (user_id, phash),
                ).fetchone()
            if existing is not None:
                return pin_json(conn, existing), True
            if image_bytes is not None:
                # картинка скачана безопасно: нормализуем и храним локально
                local_file = uploads.store_image(image_bytes, source=url)
            source_url = "" if local_file else url
            try:
                conn.execute(
                    "insert into pins (id, user_id, title, description, category, tags, width, height, "
                    "file, source_url, status, published_at, created_at, license, license_url, "
                    "canonical_url, fetch_status, fetched_at, is_external, phash) "
                    "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        pin_id,
                        user_id,
                        title,
                        description,
                        category,
                        tags_json,
                        width,
                        height,
                        local_file,
                        source_url,
                        "processing" if gated else "published",
                        None if gated else now,
                        now,
                        license_text,
                        license_url,
                        page_url,
                        fetch_status,
                        fetched_at,
                        1,
                        phash,
                    ),
                )
            except sqlite3.IntegrityError:
                # гонка двух одновременных сохранений той же страницы: уникальный
                # индекс уже содержит строку — отдаём её, а не плодим копии
                if page_url:
                    existing = conn.execute(
                        "select * from pins where user_id = ? and canonical_url = ? limit 1",
                        (user_id, page_url),
                    ).fetchone()
                if existing is not None:
                    if local_file:
                        uploads.discard(local_file)
                        local_file = ""
                    return pin_json(conn, existing), True
                raise
            init_processing_steps(conn, pin_id)
            row = row_by_id(conn, pin_id)
            pin = pin_json(conn, row)
    except Exception:
        if local_file:
            uploads.discard(local_file)
        raise
    return pin, False


def update(user_id: str, pin_id: str, body: PinUpdateBody) -> dict:
    """Править текст/теги своего пина; чужой или отсутствующий — 404."""
    with connection() as conn:
        row = row_by_id(conn, pin_id)
        if row is None or row["user_id"] != user_id:
            raise HTTPException(404, "pin not found")
        title = (body.title if body.title is not None else row["title"]).strip()[:120] or "Без названия"
        description = (body.description if body.description is not None else row["description"]).strip()[:2000]
        category = (body.category if body.category is not None else row["category"]).strip()[:40]
        raw_tags = body.tags if body.tags is not None else json.loads(row["tags"])
        tags = json.dumps(clean_tags(raw_tags), ensure_ascii=False)
        conn.execute(
            "update pins set title = ?, description = ?, category = ?, tags = ?, "
            "title_ru = '', description_ru = '' where id = ?",
            (title, description, category, tags, pin_id),
        )
        if processing_enabled():
            # правка = новый проход обработки: пин уходит с витрины до вердикта,
            # иначе «создал чистое, дописал плохое» обходило цензуру. Ручное
            # скрытие админом (published + is_hidden) не сбрасываем — иначе
            # правка возвращала бы скрытый пин на витрину. published_at
            # сохраняем: лента не должна скакать из-за правки текста.
            previous = status_of(row)
            if previous in ("rejected", "needs_review", "failed"):
                # авто-скрытие этих статусов правкой не удерживается:
                # повторная обработка решает сама
                conn.execute(
                    "update pins set status = 'processing', processing_error = '', is_hidden = 0 where id = ?",
                    (pin_id,),
                )
            else:
                conn.execute(
                    "update pins set status = 'processing', processing_error = '' where id = ?",
                    (pin_id,),
                )
            reset_processing_steps(conn, pin_id)
        updated = row_by_id(conn, pin_id)
        card = pin_json(conn, updated)
    if processing_enabled():
        # пока пин перепроверяется, в векторном индексе не должно оставаться
        # прошлой версии: обработка добавит свежие векторы и обновит снимок
        forget_vectors([pin_id])
    return card


def deletable(user_id: str, pin_id: str) -> sqlite3.Row:
    """Строка пина для удаления: право владельца проверяется здесь же."""
    with connection() as conn:
        row = row_by_id(conn, pin_id)
        if row is None or row["user_id"] != user_id:
            raise HTTPException(404, "pin not found")
        return row


def remove_row(conn: sqlite3.Connection, pin_id: str) -> None:
    conn.execute("delete from pins where id = ?", (pin_id,))


def upload_name(row: sqlite3.Row) -> str | None:
    """Имя файла картинки пина: у пина с внешней ссылкой файла у нас нет."""
    file = row["file"]
    if not file:
        return None
    if "source_url" in row.keys() and row["source_url"]:
        return None
    return file


def forget_files(rows: list[sqlite3.Row]) -> None:
    for row in rows:
        name = upload_name(row)
        if name:
            uploads.discard(name)


def slide_files(pin_ids: list[str]) -> list[str]:
    """Файлы носителей: видео и постеры. Собирать ДО удаления строк пина —
    после каскада по pin_slides перечислять будет нечего."""
    if not pin_ids:
        return []
    with connection() as conn:
        return [name for pin_id in pin_ids for name in slides.filenames_of(conn, pin_id)]


def forget_vectors(pin_ids: list[str]) -> None:
    """Эмбеддинги живут в .cache/vectors.json вне SQLite — иначе там навсегда
    остаются векторы удалённого контента."""
    if not pin_ids:
        return
    for pin_id in pin_ids:
        vector_store.remove(pin_id)
    try:
        vector_store.save()
    except OSError:
        pass


def sync_vector_snapshot(pin_id: str) -> None:
    """Догнать снимок карточки в векторном индексе после смены статуса.

    Векторизация идёт до публикации (карточка в индексе рождается со статусом
    processing), а поиск по фото отдаёт карточку прямо из индекса. После
    вердикта обновляем снимок; неопубликованный пин из индекса убираем,
    чтобы старый снимок не светился в выдаче. Ошибки файла не критичны."""
    try:
        with connection() as conn:
            row = row_by_id(conn, pin_id)
            if row is None:
                vector_store.remove(pin_id)
            elif status_of(row) == "published":
                vector_store.update_pin(pin_json(conn, row))
            else:
                vector_store.remove(pin_id)
                vector_store.save()
                return
            vector_store.save()
    except OSError:
        log.exception("vector snapshot sync failed for pin %s", pin_id)


async def vectorize(pin: dict) -> None:
    """Добавить пин в векторное хранилище: текстовый вектор и, если картинка
    лежит у нас, вектор картинки. Не критично: без модели — пропуск.

    Оба вектора в одном пространстве ruCLIP, поэтому «похожие» и фото-поиск
    работают без vision-модели и без похода в сеть.
    """
    if not embeddings_enabled():
        return
    changed = False
    try:
        text = pin_text(pin)
        embs = await embed_texts([text])
        if embs and embs[0]:
            vector_store.upsert(pin, embs[0], "text")
            changed = True
        data = pin_image_bytes(pin)
        if data:
            vector = await embed_image(data)
            if vector:
                vector_store.upsert(pin, vector, "image")
                changed = True
        if changed:
            vector_store.save()
    except Exception:
        log.exception("embedding failed for pin %s", pin.get("id"))  # поиск не критичен для загрузки


# Пороги косинуса для ЦЕНТРИРОВАННЫХ векторов (STORE_VERSION 4).
#
# Центрирование снимает общее смещение CLIP-пространства: до него несвязанные
# тексты давали ~0.49 и ранжирование было плоским, после — 0.0-0.1, а
# осмысленное совпадение 0.35-0.5. Пара «текст ↔ картинка» живёт на другой
# шкале (верное совпадение ~0.07 при шуме 0.02), поэтому порог выбирается по
# виду вектора, а не один на всё.
MIN_SCORE_TEXT = float(os.environ.get("SEARCH_TEXT_MIN_SCORE", "0.25"))
# Кросс-пара «текст ↔ картинка» живёт на более низкой шкале, чем text↔text.
MIN_SCORE_IMAGE = float(os.environ.get("SEARCH_IMAGE_HIT_MIN_SCORE", "0.05"))
# Картинка ↔ картинка (центрированные векторы): верные соседи ~0.15–0.35.
MIN_SCORE_IMAGE_IMAGE = float(os.environ.get("SEARCH_IMAGE_IMAGE_MIN_SCORE", "0.15"))
# Сырые пороги — только если для вида ещё нельзя посчитать среднее (<2 векторов).
MIN_SCORE_TEXT_RAW = float(os.environ.get("SEARCH_TEXT_MIN_SCORE_RAW", "0.6"))
MIN_SCORE_IMAGE_RAW = float(os.environ.get("SEARCH_IMAGE_HIT_MIN_SCORE_RAW", "0.25"))
MIN_SCORE_IMAGE_IMAGE_RAW = float(os.environ.get("SEARCH_IMAGE_IMAGE_MIN_SCORE_RAW", "0.8"))


def _pair_threshold(own_kind: str, cand_kind: str, centered: bool) -> float:
    """Порог косинуса по паре видов вектора (с учётом центрирован ли индекс)."""
    if own_kind == "text" and cand_kind == "text":
        return MIN_SCORE_TEXT if centered else MIN_SCORE_TEXT_RAW
    if own_kind == "image" and cand_kind == "image":
        return MIN_SCORE_IMAGE_IMAGE if centered else MIN_SCORE_IMAGE_IMAGE_RAW
    return MIN_SCORE_IMAGE if centered else MIN_SCORE_IMAGE_RAW


def _min_score(from_kind: str, to_kind: str, centered: bool) -> float:
    """Порог косинуса для пары видов и состояния центрирования.

    Значения читаются из env в момент вызова: локальный стенд и тесты могут
    переопределить порог, не перезагружая модуль. Для сырого (нецентрированного)
    индекса шкала CLIP другая — пороги выше и задаются суффиксом _RAW.
    """
    if from_kind == to_kind == "text":
        centered_key, centered_default = "SEARCH_TEXT_MIN_SCORE", 0.25
        raw_key, raw_default = "SEARCH_TEXT_MIN_SCORE_RAW", 0.6
    elif from_kind == to_kind == "image":
        centered_key, centered_default = "SEARCH_IMAGE_IMAGE_MIN_SCORE", 0.15
        raw_key, raw_default = "SEARCH_IMAGE_IMAGE_MIN_SCORE_RAW", 0.8
    else:
        centered_key, centered_default = "SEARCH_IMAGE_HIT_MIN_SCORE", 0.05
        raw_key, raw_default = "SEARCH_IMAGE_HIT_MIN_SCORE_RAW", 0.25
    key, default = (
        (centered_key, centered_default) if centered else (raw_key, raw_default)
    )
    return float(os.environ.get(key, str(default)))


def _pair_is_centered(from_kind: str, to_kind: str) -> bool:
    """Оба вектора сравнения живут в центрированном пространстве вида."""
    return bool(vector_store.means.get(from_kind)) and bool(vector_store.means.get(to_kind))


async def semantic_search(q: str, limit: int = 12, exclude_ids: list[str] | None = None) -> list[dict]:
    """Поиск по смыслу: запрос «уютная спальня» находит пины, где этих слов
    нет, но смысл тот же. Запрос векторизуется тем же эмбеддером, что и пины
    (кэш по тексту — повторные запросы бесплатны), выдача — только видимые
    пины из базы. Без ключа провайдера — пусто, поиск продолжает работать
    по подстроке.

    Не критично для ответа: любой сбой — пустой список, точные совпадения
    уже отданы."""
    query = (q or "").strip()
    if not query or limit <= 0 or not embeddings_enabled():
        return []
    try:
        embs = await embed_texts([query])
        if not embs or not embs[0]:
            return []
        skip = set(exclude_ids or [])
        top_n = max(limit, len(skip)) * 3
        # Своя шкала у text-кандидатов (центрирование mean.text) и у image-
        # кандидатов (центрирование mean.image): считаем их отдельными
        # проходами, чтобы не смешивать пространства и пороги.
        candidates: list[str] = []
        scores: dict[str, float] = {}
        text_mean = vector_store.means.get("text")
        text_q = center_vector(embs[0], text_mean)
        text_thr = MIN_SCORE_TEXT if text_mean else MIN_SCORE_TEXT_RAW
        for pid, score in vector_store.top_k_kind(text_q, top_n, "text"):
            if score >= text_thr and pid not in skip:
                candidates.append(pid)
                scores[pid] = score
        image_mean = vector_store.means.get("image")
        if image_mean:
            image_q = center_vector(embs[0], image_mean)
            image_thr = MIN_SCORE_IMAGE
        else:
            image_q = embs[0]
            image_thr = MIN_SCORE_IMAGE_RAW
        for pid, score in vector_store.top_k_kind(image_q, top_n, "image"):
            if score >= image_thr and pid not in skip and pid not in scores:
                candidates.append(pid)
                scores[pid] = score
        if not candidates:
            return []
        # Ранжируем внутри каждой шкалы отдельно: text-хиты выше image-хитов,
        # потому что их косинусы на другой (более высокой) шкале.
        candidates.sort(key=lambda pid: -scores[pid])
        with connection() as conn:
            marks = ",".join("?" for _ in candidates)
            rows = conn.execute(
                f"select * from pins where id in ({marks}) and {visible_clause()}",
                candidates,
            ).fetchall()
            order = {pid: i for i, pid in enumerate(candidates)}
            rows = sorted(rows, key=lambda r: order.get(r["id"], len(order)))
            return cards(conn, rows[:limit])
    except Exception:
        log.exception("semantic search failed for %r", query[:100])
        return []


def similar_pins(pin_id: str, limit: int = 12) -> list[dict]:
    """Похожие пины: по вектору из хранилища, при его отсутствии — фолбэк
    по категории и пересечению тегов.

    Идентификаторы и оценки берём из индекса, а карточки собираем из базы:
    индекс может устареть (пин скрыт модерацией или удалён), а живая строка
    даёт и свежие счётчики, и фильтр видимости."""
    if not pin_id:
        return []
    own_vectors = vector_store.vectors_of(pin_id)
    candidates: list[str] = []
    if own_vectors:
        # Сравниваем все доступные виды пина (text и/или image) со всеми видами
        # кандидатов: у пары своя шкала и свой порог (центрированный или сырой).
        best: dict[str, float] = {}
        for it in vector_store.items:
            pid = it["pin"].get("id")
            if not pid or pid == pin_id:
                continue
            other = it.get("vector")
            if not other:
                continue
            other_kind = it.get("kind", "text")
            for own_kind, own_vector in own_vectors.items():
                if len(own_vector) != len(other):
                    continue
                score = cosine(own_vector, other)
                centered = _pair_is_centered(own_kind, other_kind)
                if score < _min_score(own_kind, other_kind, centered):
                    continue
                if pid not in best or score > best[pid]:
                    best[pid] = score
        ordered = sorted(best.items(), key=lambda kv: -kv[1])
        # запас на скрытые/удалённые в БД, но не весь индекс
        candidates = [pid for pid, _ in ordered[: max(limit * 4, 40)]]
    if candidates:
        with connection() as conn:
            result = _cards_with_snapshots(conn, candidates, limit)
            if result:
                return result
    # фолбэк: у пина нет вектора (внешний ещё не проиндексирован, у свежего
    # пользовательского вектор появляется после фоновой задачи vectorize, а
    # после порога кандидатов в БД может не остаться вовсе)
    fallback = _similar_by_meta(pin_id, limit)
    if not fallback:
        return []
    with connection() as conn:
        marks = ",".join("?" for _ in fallback)
        rows = conn.execute(
            f"select * from pins where id in ({marks}) and {visible_clause()}",
            fallback,
        ).fetchall()
        order = {pid: i for i, pid in enumerate(fallback)}
        rows = sorted(rows, key=lambda r: order.get(r["id"], len(order)))
        return cards(conn, rows[:limit])


def similar_to_board(
    board_id: str, viewer_id: str | None = None, limit: int = 12
) -> list[dict]:
    """Пины, похожие на содержимое доски: усреднённый вектор её пинов.

    Секретную доску видит только владелец (как в public_board). Центроиды
    считаются раздельно по видам (text/image), кандидаты — только видимые
    пины из БД, сама доска из выдачи исключается.
    """
    limit = max(1, min(int(limit or 12), 40))
    with connection() as conn:
        board = conn.execute(
            "select id, user_id, is_secret from boards where id = ?", (board_id,)
        ).fetchone()
        if board is None:
            raise HTTPException(404, "board not found")
        if board["is_secret"] and board["user_id"] != viewer_id:
            raise HTTPException(404, "board not found")
        board_ids = [
            r["pin_id"]
            for r in conn.execute(
                "select pin_id from board_pins where board_id = ? "
                "order by added_at desc limit 200",
                (board_id,),
            ).fetchall()
        ]
    if not board_ids:
        return []
    board_set = set(board_ids)

    centroids: dict[str, list[float]] = {}
    for kind in ("text", "image"):
        acc: list[float] | None = None
        count = 0
        for it in vector_store.items:
            if (
                it["pin"].get("id") not in board_set
                or it.get("kind", "text") != kind
                or not it.get("vector")
            ):
                continue
            vec = it["vector"]
            if acc is None:
                acc = [0.0] * len(vec)
            for i, x in enumerate(vec):
                if i < len(acc):
                    acc[i] += x
            count += 1
        if acc and count > 0:
            norm = sum(x * x for x in acc) ** 0.5
            if norm > 0:
                centroids[kind] = [x / norm for x in acc]
    if not centroids:
        return []

    centered = bool(vector_store.means)
    best: dict[str, float] = {}
    for it in vector_store.items:
        pid = it["pin"].get("id")
        if not pid or pid in board_set:
            continue
        cand_kind = it.get("kind", "text")
        query = centroids.get(cand_kind)
        vec = it.get("vector")
        if query is None or not vec:
            continue
        score = cosine(query, vec)
        if score < _min_score(cand_kind, cand_kind, centered):
            continue
        if score > best.get(pid, -1.0):
            best[pid] = score
    candidates = [
        pid for pid, _ in sorted(best.items(), key=lambda kv: -kv[1])[: limit * 4]
    ]
    if not candidates:
        return []
    with connection() as conn:
        return _cards_with_snapshots(conn, candidates, limit)


def _cards_with_snapshots(conn, candidates: list[str], limit: int) -> list[dict]:
    """Карточки кандидатов в порядке убывания похожести.

    Свои пины (up-…) берём свежими из БД — с актуальными счётчиками и
    фильтром видимости. Внешние (ov-…, wh-…, wpp-…, музеи…) в таблице pins не
    хранятся вовсе: их снимок лежит в векторном индексе, его и отдаём. Для
    своих снимок из индекса не используем — иначе скрытый или удалённый пин
    всплыл бы в «похожих».
    """
    if not candidates:
        return []
    marks = ",".join("?" for _ in candidates)
    rows = conn.execute(
        f"select * from pins where id in ({marks}) and {visible_clause()}",
        candidates,
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    cand_set = set(candidates)
    snapshot: dict[str, dict] = {}
    for it in vector_store.items:
        pid = it["pin"].get("id")
        if pid in cand_set and pid not in by_id and pid not in snapshot:
            snapshot[pid] = it["pin"]
    result: list[dict] = []
    for pid in candidates:
        if pid in by_id:
            result.extend(cards(conn, [by_id[pid]]))
        elif not pid.startswith("up-") and pid in snapshot:
            result.append(snapshot[pid])
        if len(result) >= limit:
            break
    return result[:limit]


def _tags_of(raw) -> set[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except (ValueError, TypeError):
            return set()
    if not isinstance(raw, (list, tuple)):
        return set()
    return {str(tag).strip().lower() for tag in raw if str(tag).strip()}


def _similar_by_meta(pin_id: str, limit: int) -> list[str]:
    """Фолбэк без вектора: та же категория или общие теги.

    Ранжирование — по числу общих тегов (убыв.), затем свежие сверху. Если
    ни категории, ни тегов нет (или совпадений не нашлось) — пустой список:
    «любые свежие» не являются похожими."""
    if limit <= 0:
        return []
    with connection() as conn:
        row = row_by_id(conn, pin_id)
        if row is None:
            return []
        own_category = (row["category"] or "").strip()
        own_tags = _tags_of(row["tags"])
        if not own_category and not own_tags:
            return []
        rows = conn.execute(
            f"select id, category, tags, created_at from pins where id != ? and {visible_clause()} "
            "order by created_at desc",
            (pin_id,),
        ).fetchall()
        scored: list[tuple[int, float, str]] = []
        for r in rows:
            same_category = bool(own_category) and (r["category"] or "").strip() == own_category
            common = len(own_tags & _tags_of(r["tags"]))
            if not same_category and common == 0:
                continue
            scored.append((-common, -float(r["created_at"] or 0), r["id"]))
        scored.sort()
        return [pid for _common, _created, pid in scored[:limit]]
