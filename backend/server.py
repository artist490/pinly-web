# Сборка приложения: логи, CORS, middleware и ПОРЯДОК включения маршрутов.
#
# Запуск (из каталога web, чтобы кэш и env-файл совпадали с Node-версией):
#   pip install -r backend/requirements.txt
#   python -m uvicorn backend.app:app --port 8000
#
# Порядок включения маршрутов load-bearing: Starlette матчает пути в порядке
# регистрации, поэтому статические сегменты должны быть объявлены раньше
# параметрических — /api/chats/unread до /api/chats/{chat_id} (routers/chats),
# /api/media/external до /api/media/{media_id} (routers/media),
# /api/pins/from-url до /api/pins/{pin_id} (routers/pins). Внутри доменов
# порядок соблюдён в самих роутерах, а здесь — порядок между ними:
# /api/boards/* и /api/users/* раньше /api/boards/{id}/public, а лента
# (/api/feed, /api/pin/{id}) подключается последней, чтобы не перекрывать
# /api/feed/subscriptions и /api/pin/{id}/comments.

import asyncio
import logging
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .db import DATA_DIR, DB_PATH, WEB_ROOT, connection, init_db
from . import jobs, mail, ratelimit, wbchat, wbbot
from .embeddings import store
from .routers import auth, boards, chats, events, feed as feed_routes
from .routers import (
    devices,
    embeddings as embeddings_routes,
    translate as translate_routes,
    groups,
    img,
    likes,
    media,
    live as live_routes,
    mealdb,
    notifications,
    pins as pins_routes,
    wbchat as wbchat_routes,
)
from .routers import moderation, seo, social, tags
from .routers import search_history as search_history_routes
from .routers import admin as admin_routes

log = logging.getLogger("pinly")


def init_sentry() -> None:
    """Ошибки в Sentry. DSN публичный, но задаётся окружением: без него SDK
    не инициализируется и импорт ничего не тянет. В приложении (Expo) Sentry
    уже подключён тем же способом — здесь только бэкенд."""
    dsn = os.environ.get("PINLY_SENTRY_DSN", "").strip()
    if not dsn:
        return
    try:
        import sentry_sdk

        # ошибки без трейсинга: дешевле и для старта достаточно
        sentry_sdk.init(dsn=dsn, send_default_pii=False, traces_sample_rate=0.0)
        log.info("sentry подключён")
    except Exception:
        # мониторинг не должен ронять запуск
        log.exception("sentry не инициализирован")


def configure_logging() -> None:
    """Один корневой логгер вместо молчаливых except по всему коду.

    Формат с уровнем и именем модуля: в journalctl/логах VPS этого хватает,
    чтобы найти причину, не включая трейсер.
    """
    level = os.environ.get("PINLY_LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(handler)
    root.setLevel(level)


def load_dotenv(path) -> None:
    """Env из web/.env.local (простая загрузка, без внешних зависимостей).

    Вызывается после импорта модулей: пути и счётчик итераций PBKDF2
    вычисляются при импорте, а остальное читается на каждом запросе.
    """
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("'\"")
            os.environ.setdefault(k, v)
    except OSError:
        pass


# Разрешённые источники запросов: по умолчанию локальный сайт, в проде
# задаётся через PINLY_CORS_ORIGINS (через запятую).
#
# localhost:8081 — dev-сервер Metro/Expo: веб-версия Expo и отладчик шлют
# запросы из его origin. Нативные сборки Origin не присылают вовсе, поэтому
# боевой домен здесь не нужен.
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "PINLY_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8081",
    ).split(",")
    if o.strip()
]


@asynccontextmanager
def warm_models() -> None:
    """Прогрев локальных моделей в фоновом потоке при старте.

    Без него первый поиск платит ~0.9 с за загрузку ruCLIP, а первый пост —
    ~1 с за NSFW-классификатор. Модели необязательны по дизайну, поэтому
    любая ошибка прогрева — только строка в логе, не падение сайта.
    """
    from . import embeddings, local_moderation

    if embeddings.embeddings_enabled():
        try:
            embeddings.local_embed.encoder().warmup()
            log.info("прогрев: ruCLIP готов (%s)", embeddings.embed_model())
        except Exception:
            log.exception("прогрев ruCLIP не удался")
    if local_moderation.enabled():
        try:
            local_moderation.warmup()
            log.info("прогрев: NSFW-классификатор готов")
        except Exception:
            log.exception("прогрев NSFW не удался")
    # Текстовая модерация (мат, спам, фишинг-ссылки): три маленькие ONNX-модели.
    from . import local_text_moderation

    if local_text_moderation.enabled():
        try:
            local_text_moderation.warmup()
            log.info("прогрев: текстовая модерация готова")
        except Exception:
            log.exception("прогрев текстовой модерации не удался")
    # Переводчик: греем только ru-en - он нужен каждому поиску с русским
    # запросом (внешние API англоязычные). en-ru остаётся ленивым: латинские
    # запросы редки, а 50 МБ RAM пусть лежат до первого такого.
    try:
        from . import translate as translate_mod

        if translate_mod.enabled():
            translate_mod.instance().translate("прогрев", target="en")
            log.info("прогрев: переводчик ru-en готов")
    except Exception:
        log.exception("прогрев переводчика не удался")


STARTED_AT = time.time()


def _maintenance_once() -> None:
    """Чистка накопившегося мусора при старте: раз за процесс, фоном.

    events/email_codes/password_resets только растут (см. docs/maintenance-plan.md),
    а руками ходить на сервер ради delete никто не будет. Ошибки — в лог.
    """
    try:
        from . import maintenance

        report = maintenance.run()
        log.info("maintenance: %s", report)
    except Exception:
        log.exception("maintenance не удалась")


async def lifespan(_app: FastAPI):
    configure_logging()
    init_sentry()
    mail.startup_check()
    store.load()
    # Прогрев в фоне: сайт начинает отвечать сразу, модели догружаются сами.
    threading.Thread(target=warm_models, name="warm-models", daemon=True).start()
    threading.Thread(target=_maintenance_once, name="maintenance", daemon=True).start()
    worker = None
    if jobs.enabled() and not jobs.inline():
        worker = asyncio.create_task(jobs.worker_loop())
    # WB Chat-бот: long polling в фоне, без публичного вебхука. Флаг без
    # токена — не ошибка запуска, но канал не работает: пишем в лог.
    chat_bot = None
    if wbchat.enabled():
        chat_bot = asyncio.create_task(wbbot.run_loop())
    elif os.environ.get("PINLY_WBCHAT_ENABLED") == "1":
        log.warning("WB Chat-бот: PINLY_WBCHAT_ENABLED=1, но токен не задан — канал выключен")
    log.info("pinly backend ready (data dir %s)", DATA_DIR)
    yield
    if chat_bot is not None:
        chat_bot.cancel()
        try:
            await chat_bot
        except asyncio.CancelledError:
            pass
    if worker is not None:
        worker.cancel()
        # даём воркеру корректно выйти: отмена всплывает в нём как CancelledError
        try:
            await worker
        except asyncio.CancelledError:
            pass


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QR_TOKEN_RE = re.compile(r"/api/auth/qr/[^/]+")


def _request_id(incoming: str | None) -> str:
    """Клиентский X-Request-Id попадает в лог и в ответ: принимаем только
    короткое безопасное значение, иначе генерируем свой."""
    if incoming and _REQUEST_ID_RE.match(incoming):
        return incoming
    return uuid.uuid4().hex[:12]


async def access_log(request: Request, call_next):
    """Request-id + длительность: без этого в логах нельзя связать жалобу
    пользователя с конкретным запросом."""
    path = request.url.path
    # токен QR — одноразовый секрет входа: в логах его не пишем
    log_path = _QR_TOKEN_RE.sub("/api/auth/qr/{token}", path)
    request_id = _request_id(request.headers.get("x-request-id"))
    started = time.monotonic()
    try:
        response: Response = await call_next(request)
    except Exception:
        log.exception("%s %s -> 500 (%s)", request.method, _QR_TOKEN_RE.sub("/api/auth/qr/{token}", path), request_id)
        raise
    ms = (time.monotonic() - started) * 1000
    response.headers["X-Request-Id"] = request_id
    # картинки не логируем: это шум, а не события приложения
    if not path.startswith(("/api/uploads", "/api/img")):
        log.info(
            "%s %s -> %s %.0fms %s",
            request.method,
            log_path,
            response.status_code,
            ms,
            request_id,
        )
    return response


# Заголовки безопасности для ответов API. Страницы получают их из
# next.config.ts, но на rewrites в чужой origin (а бэкенд — именно такой)
# заголовки Next не применяются: /api/* уходит сюда, и без этой прослойки
# JSON-ответы остались бы без nosniff и frame-защиты.
#
# CSP на JSON смысла не несёт, но и не мешает. Исключение — сами файлы
# (/api/uploads, /api/img): их открывают прямой навигацией, а там CSP
# применяется к документу и могла бы сломать встроенный просмотрщик видео.
# Этим путям достаются только nosniff и frame-запрет.
#
# HSTS здесь не ставится намеренно: его место — TLS-терминатор (nginx, Caddy,
# Netlify), иначе на http-стенде заголовок залипнет в браузере.
FILE_PATHS = ("/api/uploads/", "/api/img")

BASE_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"


async def security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    for key, value in BASE_SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    if not request.url.path.startswith(FILE_PATHS):
        response.headers.setdefault("Content-Security-Policy", API_CSP)
    return response


def create_app() -> FastAPI:
    if os.environ.get("PINLY_ENV") == "production" and ratelimit.disabled():
        # Флаг нужен только тестам; в проде он молча снял бы все лимиты входа.
        raise RuntimeError("PINLY_DISABLE_RATE_LIMIT=1 запрещён при PINLY_ENV=production")
    app = FastAPI(title="Pinly Python backend", lifespan=lifespan)
    # Сжатие JSON-ответов: карточки пинов и выдача поиска — это повторяющийся
    # текст, GZip даёт ~5x на размере тела за копеечный CPU. Порог 1 КБ:
    # мелочь не жмём, заголовки дороже.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # Authorization — транспорт нативного приложения. Без него префлайт
        # отклоняет любой запрос с Bearer, и приложение не авторизуется вовсе.
        # X-Request-Id остаётся: его шлёт клиент, чтобы связать лог с жалобой.
        allow_headers=["Content-Type", "X-Request-Id", "Authorization"],
        # allow_credentials нужен веб-версии Expo (она может нести куку);
        # список origin'ов при этом явный — звёздочки нет и быть не может.
        allow_credentials=True,
    )
    app.middleware("http")(access_log)
    app.middleware("http")(security_headers)

    load_dotenv(WEB_ROOT / ".env.local")
    init_db()

    @app.get("/healthz")
    def healthz():
        """Healthcheck для контейнера и мониторинга: жив ли процесс, доступна
        ли БД и не копится ли очередь фоновых задач."""
        with connection() as conn:
            conn.execute("select 1").fetchone()
            queued = conn.execute(
                "select count(*) as c from jobs where status = 'queued'"
            ).fetchone()["c"]
            failed = conn.execute(
                "select count(*) as c from jobs where status = 'failed'"
            ).fetchone()["c"]
        # uptime и размер БД: мониторинг отличает «перезапустился» от
        # «живёт неделю», а рост базы виден без захода на машину.
        return {
            "ok": True,
            "uptime_s": int(time.time() - STARTED_AT),
            "db_bytes": DB_PATH.stat().st_size if DB_PATH.exists() else 0,
            "jobs": {"queued": queued, "failed": failed},
        }

    # Фронтенд попадает сюда через rewrites в next.config.ts.
    app.include_router(auth.router)  # /api/auth/*
    app.include_router(boards.router)  # /api/boards*
    app.include_router(likes.router)  # /api/likes*, /api/taste/pins
    app.include_router(search_history_routes.router)  # /api/search/history, /api/taste/profile
    app.include_router(pins_routes.router)  # /api/pins*, /api/uploads/*, /api/user-pins
    app.include_router(media.router)  # /api/media*
    app.include_router(social.router)  # /api/users/*, комментарии, /api/feed/subscriptions
    app.include_router(groups.router)  # /api/groups* — сообщества по тематикам
    app.include_router(chats.router)  # /api/chats*, /api/messages/*
    app.include_router(mealdb.router)  # /api/mealdb/* — прокси TheMealDB
    app.include_router(notifications.router)  # /api/notifications*
    app.include_router(wbchat_routes.router)  # /api/wbchat* — привязка WB Chat-бота
    app.include_router(live_routes.router)  # /api/live — SSE-поток событий человека
    app.include_router(devices.router)  # /api/devices* — токены push-устройств
    app.include_router(tags.router)  # /api/tags/* — тренды и страницы тегов
    app.include_router(moderation.router)  # /api/reports, /api/admin/reports*
    app.include_router(admin_routes.router)  # /api/admin/* — панель владельца
    app.include_router(events.router)  # /api/ev* — события продукта (см. events.py)
    app.include_router(seo.router)  # /api/seo/urls — адреса для sitemap.ts
    app.include_router(feed_routes.router)  # /api/pin/{id} — деталь пина-загрузки для Node-ленты
    app.include_router(img.router)  # /api/img/download — оригинал; /api/img отдаёт Node
    app.include_router(embeddings_routes.router)  # /api/embeddings/* — векторы для Node (только loopback)
    app.include_router(translate_routes.router)  # /api/translate — ru<->en для поиска (только loopback)
    return app
