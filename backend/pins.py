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

from . import accounts, boards, likes, slides, uploads, video
from .db import connection

log = logging.getLogger("pinly.pins")
from .embeddings import (
    center_vector,
    embed_image,
    embed_texts,
    embeddings_enabled,
    pin_image_bytes,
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
        # владелец видит свой обрабатывающийся/отклонённый пин: превью
        # страницы, трекер обработки и апелляцию без неё не показать
        if viewer_id and row["user_id"] == viewer_id and status_of(row) != "published":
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


def popular_tags(limit: int = 12) -> list[dict]:
    """Самые частые теги по всем пинам — «тренды» для главной и поиска.

    Группировка тоже в Python: SQL-группировка по lower() склеила бы
    только латиницу, а кириллические дубли разъехались бы."""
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
    return [{"tag": tag, "count": count} for tag, count in best]


def pins_of_user(conn: sqlite3.Connection, user_id: str, limit: int | None = None) -> list[sqlite3.Row]:
    """Все пины автора (так их вычитывает стирание аккаунта) либо первые `limit`.

    Потолок нужен серверному рендеру профиля: без него страница мастера с
    тысячей загрузок отдаёт тысячу карточек в HTML.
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
    /api/uploads, чтобы файл неопубликованного пина не отдавался гостям.
    Файлы без пина (аватар, медиатека) сюда не попадают — None."""
    row = conn.execute(
        "select id as pin_id, user_id, status from pins where file = ? limit 1", (name,)
    ).fetchone()
    if row is not None:
        return row
    return conn.execute(
        "select p.id as pin_id, p.user_id, p.status from pins p "
        "join pin_slides s on s.pin_id = p.id "
        "where s.file = ? or s.poster = ? limit 1",
        (name, name),
    ).fetchone()


def clean_tags(raw: str) -> list[str]:
    tags = [t.strip().lstrip("#") for t in (raw or "").split(",")]
    return [t for t in tags if t][:8]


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

    pin_id = f"up-{uuid.uuid4().hex}"
    now = time.time()
    gated = processing_enabled()
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, description, category, tags, width, height, file, status, published_at, created_at) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
    """Пин с картинкой на внешнем хостинге: файл не скачиваем, только
    записываем ссылку. Хост картинки должен быть в разрешённых —
    раздача всё равно идёт через наш прокси /api/img.

    page_meta приходит от backend/pagereader.py для «Сохранить по ссылке»;
    без него сохраняется обратная совместимость со старым source_url картинки.
    Возвращает (карточка, признак дубля).
    """
    page_url = ""
    license_text = ""
    license_url = ""
    fetch_status = ""
    fetched_at: float | None = None
    phash = ""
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
    if not is_allowed_img_host(host):
        raise HTTPException(400, "host not allowed")

    pin_id = f"up-{uuid.uuid4().hex}"
    gated = processing_enabled()
    now = time.time()
    title = (title.strip() or "Без названия")[:120]
    description = description.strip()[:2000]
    category = body.category.strip()[:40]
    tags_json = json.dumps(body.tags[:8], ensure_ascii=False)
    width = max(1, min(width, 20000))
    height = max(1, min(height, 20000))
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
        try:
            conn.execute(
                "insert into pins (id, user_id, title, description, category, tags, width, height, "
                "file, source_url, status, published_at, created_at, license, license_url, "
                "canonical_url, fetch_status, fetched_at, is_external, phash) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pin_id,
                    user_id,
                    title,
                    description,
                    category,
                    tags_json,
                    width,
                    height,
                    url,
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
                return pin_json(conn, existing), True
            raise
        init_processing_steps(conn, pin_id)
        row = row_by_id(conn, pin_id)
        pin = pin_json(conn, row)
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
        tags = json.dumps(
            body.tags[:8] if body.tags is not None else json.loads(row["tags"]), ensure_ascii=False
        )
        conn.execute(
            "update pins set title = ?, description = ?, category = ?, tags = ? where id = ?",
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
        text = ". ".join([pin["title"], pin["description"], pin["category"], *pin["tags"]])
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
MIN_SCORE_IMAGE = float(os.environ.get("SEARCH_IMAGE_HIT_MIN_SCORE", "0.05"))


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
        # Запрос центрируется тем же средним, что и индекс (vector-store, v4).
        centered = center_vector(embs[0], vector_store.means.get("text"))
        hits = vector_store.top_k(centered, max(limit, len(exclude_ids or [])) * 3, with_kind=True)
        skip = set(exclude_ids or [])
        candidates = [
            pid
            for pid, score, kind in hits
            if score >= (MIN_SCORE_IMAGE if kind == "image" else MIN_SCORE_TEXT) and pid not in skip
        ]
        if not candidates:
            return []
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
    vector = vector_store.vector_of(pin_id)
    if vector:
        # Вектор пина может быть и текстовым, и картинным — сравнение с ним
        # идёт по шкале его вида (как в семантическом поиске).
        own_kind = vector_store.kind_of(pin_id) or "text"
        hits = vector_store.top_k(vector, limit * 2, exclude_id=pin_id, with_kind=True)
        candidates = [
            pid
            for pid, score, kind in hits
            if score >= (MIN_SCORE_IMAGE if kind == "image" and own_kind == "image" else MIN_SCORE_TEXT)
        ]
    else:
        # фолбэк: внешние пины (ov-…, wc-…) вектора не имеют, а у свежих
        # пользовательских вектор появляется после фоновой задачи vectorize
        candidates = _similar_by_meta(pin_id, limit * 2)
    if not candidates:
        return []
    with connection() as conn:
        marks = ",".join("?" for _ in candidates)
        rows = conn.execute(
            f"select * from pins where id in ({marks}) and {visible_clause()}",
            candidates,
        ).fetchall()
        # порядок — по убыванию похожести из индекса
        order = {pid: i for i, pid in enumerate(candidates)}
        rows = sorted(rows, key=lambda r: order.get(r["id"], len(order)))
        return cards(conn, rows[:limit])


def _similar_by_meta(pin_id: str, limit: int) -> list[str]:
    """Фолбэк без вектора: та же категория, при тегах — пересечение хотя бы
    по одному. Схожесть не ранжируем, порядок — свежие сверху."""
    with connection() as conn:
        row = row_by_id(conn, pin_id)
        if row is None:
            return []
        if row["category"]:
            rows = conn.execute(
                f"select id from pins where category = ? and id != ? and {visible_clause()} "
                "order by created_at desc limit ?",
                (row["category"], pin_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"select id from pins where id != ? and {visible_clause()} "
                "order by created_at desc limit ?",
                (pin_id, limit),
            ).fetchall()
        return [r["id"] for r in rows]
