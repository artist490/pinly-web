# Версионированные миграции схемы.
#
# Раньше список колонок лежал в db.py и применялся «попробовал — колонка уже
# есть — пропустил». С ростом числа таблиц (устройства, кампании, челленджи)
# такой список перестал помещаться в голове: не видно, какие шаги уже
# применены на конкретной базе и что будет при следующем запуске.
#
# Теперь каждая миграция — отдельная запись с номером. Применённые номера
# живут в таблице schema_migrations: миграция выполняется один раз за жизнь
# базы, и новые шаги могут быть неидемпотентными (например, заливка данных).
#
# Правила:
#   • номера только в конец списка — применённая миграция не меняется никогда;
#   • базовый выпуск 0001 повторяет старое поведение (alter + try/except),
#     поэтому старая база .data поднимается без ручных шагов: колонки уже
#     есть, «колонка уже есть» — норма, номер записывается;
#   • каждый шаг — короткий DDL без логики: данные не трогаем.

import logging
import sqlite3
import time

log = logging.getLogger("pinly.migrations")


class Migration:
    def __init__(self, version: str, title: str, statements: tuple[str, ...]) -> None:
        self.version = version
        self.title = title
        self.statements = statements


# Базовый выпуск: вся история колонок из db.MIGRATIONS и индексов из
# POST_MIGRATIONS. Заявления идемпотентны, как и раньше.
MIGRATIONS: list[Migration] = [
    Migration(
        "0001-baseline",
        "колонки, появившиеся после первой версии базы",
        (
            "alter table users add column avatar_url text",
            "alter table boards add column is_secret integer not null default 0",
            "alter table pins add column source_url text",
            "alter table media add column external_url text",
            "alter table events add column source text",
            "alter table comments add column parent_id text",
            "alter table pins add column is_hidden integer not null default 0",
            "alter table users add column is_blocked integer not null default 0",
            # номер поколения сессий: растёт при выходе и бане, старые токены
            # перестают совпадать с ним и больше не открывают ничего
            "alter table users add column session_version integer not null default 0",
            # авто-модерация пинов: жалоба от системы (reporter_id=NULL)
            # помечается флагом auto_review, пояснение вердикта уходит в detail
            "alter table reports add column auto_review integer not null default 0",
            "alter table reports add column detail text",
            # адрес подтверждения хранится в самой заявке: картинку QR отдаёт
            # отдельный GET без тела, и восстановить из него origin браузера
            # неоткуда
            "alter table qr_logins add column approve_url text",
            # подтверждение почты: у старых аккаунтов default=1, новый
            # register() вставляет 0 явно и выдаёт сессию только после
            # verify-email
            "alter table users add column email_verified integer not null default 1",
            # контекст QR-запроса: телефон показывает, чей браузер просит вход
            "alter table qr_logins add column user_agent text",
            "alter table qr_logins add column ip text",
            # индексы по свежедобавленным колонкам: в SCHEMA их ставить нельзя —
            # на старой базе таблица уже существует
            "create index if not exists comments_parent_idx on comments (parent_id)",
        ),
    ),

    Migration(
        "0002-jobs",
        "очередь фоновых задач: эмбеддинг, авто-модерация и письма уходят "
        "из запроса в воркер",
        (
            # retry-политика: attempts растёт с каждой неудачей, воркер берёт
            # задачи с run_at <= now; payload — JSON с аргументами обработчика
            "create table if not exists jobs ("
            "  id         text primary key,"
            "  kind       text not null,"
            "  payload    text not null default '{}',"
            "  status     text not null default 'queued',"  # queued | running | done | failed
            "  run_at     real not null,"
            "  attempts   integer not null default 0,"
            "  max_attempts integer not null default 3,"
            "  last_error text,"
            "  created_at real not null,"
            "  updated_at real not null"
            ")",
            "create index if not exists jobs_due_idx on jobs (status, run_at)",
        ),
    ),
    Migration(
        "0003-alt",
        "alt-описание картинки от ИИ: доступность и SEO",
        (
            # пустая строка = alt ещё не сгенерирован; пишется один раз,
            # правки текста пина его не трогают
            "alter table pins add column alt text not null default ''",
        ),
    ),
    Migration(
        "0004-push",
        "токены устройств для push-уведомлений (Expo Push API)",
        (
            # один токен — одно устройство. last_seen: неактуальные токены
            # (переприрегистрация, удаление приложения) чистит отдельная задача
            "create table if not exists device_tokens ("
            "  token      text primary key,"
            "  user_id    text not null references users(id) on delete cascade,"
            "  platform   text not null default 'android',"
            "  created_at real not null,"
            "  last_seen  real not null"
            ")",
            "create index if not exists device_tokens_user_idx on device_tokens (user_id)",
        ),
    ),
    Migration(
        "0005-appeals",
        "апелляции авторов на скрытые модерацией пины",
        (
            # одна апелляция на пин: повторная — та же просьба, а не новый кейс
            "create table if not exists appeals ("
            "  id         text primary key,"
            "  pin_id     text not null,"
            "  user_id    text not null references users(id) on delete cascade,"
            "  text       text not null default '',"
            "  status     text not null default 'open',"  # open | restored | kept
            "  created_at real not null,"
            "  resolved_at real"
            ")",
            "create index if not exists appeals_status_idx on appeals (status, created_at)",
        ),
    ),
    Migration(
        "0006-admin-audit",
        "журнал действий администратора: кто, что и над чем сделал в панели",
        (
            # Админка необратимо удаляет аккаунты и пины — без следа нельзя:
            # по журналу видно, кто и когда применил действие. Строки не
            # чистятся сами: это след для разбора жалоб, а не метрика.
            "create table if not exists admin_audit ("
            "  id          integer primary key autoincrement,"
            "  actor_id    text not null default '',"
            "  actor_email text not null default '',"
            "  action      text not null,"
            "  target_type text not null default '',"
            "  target_id   text not null default '',"
            "  detail      text not null default '',"
            "  created_at  real not null"
            ")",
            "create index if not exists admin_audit_created_idx on admin_audit (created_at desc)",
        ),
    ),
    Migration(
        "0007-pin-created-idx",
        "индекс по дате создания пина: лента и поиск сортируют по created_at desc",
        (
            # Без индекса каждый запрос ленты сортирует всю таблицу pins.
            # desc в индексе позволяет SQLite читать строки уже в нужном
            # порядке, без шага сортировки.
            "create index if not exists pins_created_idx on pins (created_at desc)",
        ),
    ),
    Migration(
        "0008-pin-processing",
        "отложенная публикация: статус пина и шаги обработки (prepare, "
        "локальная цензура, векторизация)",
        (
            # default 'published' — существующие пины уже на витрине, миграция
            # не должна уводить их в обработку; новые вставляет pins.create_*
            # явно со статусом processing
            "alter table pins add column status text not null default 'published'",
            "alter table pins add column published_at real",
            "alter table pins add column processing_error text",
            "update pins set published_at = created_at where published_at is null",
            "create table if not exists pin_processing_steps ("
            "  pin_id      text not null references pins(id) on delete cascade,"
            "  step        text not null,"  # prepare | moderation_local | embeddings
            "  status      text not null default 'queued',"  # queued|running|done|skipped|failed
            "  detail      text,"
            "  attempts    integer not null default 0,"
            "  started_at  real,"
            "  finished_at real,"
            "  primary key (pin_id, step)"
            ")",
            "create index if not exists pins_status_idx on pins (status, created_at desc)",
        ),
    ),
    Migration(
        "0009-wbchat-bot",
        "WB Chat-бот: привязка чата к аккаунту и одноразовые коды",
        (
            # один чат — один аккаунт и наоборот; chat_id приходит от сервиса
            # числом (у личного чата совпадает с номером человека)
            "create table if not exists wbchat_links ("
            "  user_id    text primary key references users(id) on delete cascade,"
            "  chat_id    integer not null unique,"
            "  created_at real not null"
            ")",
            # код из /settings, одноразовый; в code лежит HMAC-хэш, а не сам
            # код; used_at — погашен первым /start
            "create table if not exists wbchat_link_codes ("
            "  code       text primary key,"
            "  user_id    text not null references users(id) on delete cascade,"
            "  expires_at real not null,"
            "  created_at real not null,"
            "  used_at    real"
            ")",
            "create index if not exists wbchat_link_codes_user_idx on wbchat_link_codes (user_id)",
        ),
    ),
    Migration(
        "0010-wbchat-verification",
        "Подтверждение почты через WB Chat: одноразовые коды",
        (
            "create table if not exists wbchat_verifications ("
            "  code_hash   text primary key,"
            "  user_id     text not null references users(id) on delete cascade,"
            "  expires_at  real not null,"
            "  created_at  real not null,"
            "  consumed_at real,"
            "  claimed_at  real"
            ")",
            "create index if not exists wbchat_verifications_user_idx "
            "on wbchat_verifications (user_id)",
        ),
    ),
    Migration(
        "0011-pin-external-meta",
        "внешние пины по ссылке: лицензия, канонический адрес, статус чтения и pHash",
        (
            # Пустые значения — старые пины и загрузки с устройства: поля
            # заполняются только для «Сохранить по ссылке» / внешних источников.
            "alter table pins add column license text not null default ''",
            "alter table pins add column license_url text not null default ''",
            "alter table pins add column canonical_url text not null default ''",
            "alter table pins add column fetch_status text not null default ''",
            "alter table pins add column fetched_at real",
            "alter table pins add column is_external integer not null default 0",
            "alter table pins add column phash text not null default ''",
            # один и тот же канонический адрес у одного автора — одна карточка;
            # пустые значения не участвуют в ограничении (partial unique index)
            "create unique index if not exists pins_user_canonical_idx "
            "on pins (user_id, canonical_url) where canonical_url <> ''",
            "create index if not exists pins_phash_idx on pins (phash) where phash <> ''",
        ),
    ),
    Migration(
        "0012-search-history",
        "история поиска пользователя: текстовые запросы и векторы фото для "
        "персональной ленты",
        (
            "create table if not exists search_history ("
            "  id          integer primary key autoincrement,"
            "  user_id     text not null references users(id) on delete cascade,"
            "  kind        text not null,"  # text | image
            "  query       text not null default '',"
            "  query_hash  text not null,"
            "  category    text not null default '',"
            "  vector      text not null default '',"
            "  model       text not null default '',"
            "  dim         integer not null default 0,"
            "  uses        integer not null default 1,"
            "  created_at  real not null,"
            "  last_used_at real not null"
            ")",
            "create unique index if not exists search_history_user_hash_idx "
            "on search_history (user_id, query_hash)",
            "create index if not exists search_history_user_recent_idx "
            "on search_history (user_id, last_used_at desc)",
        ),
    ),
    Migration(
        "0013-feed-feedback",
        "обратная связь по ленте: «меньше такого» — минус-сигнал для подбора",
        (
            "create table if not exists feed_feedback ("
            "  user_id    text not null references users(id) on delete cascade,"
            "  pin_id     text not null,"
            "  kind       text not null default 'less',"
            "  created_at real not null,"
            "  primary key (user_id, pin_id)"
            ")",
            "create index if not exists feed_feedback_user_idx "
            "on feed_feedback (user_id, created_at desc)",
        ),
    ),
    Migration(
        "0014-social-layer",
        "социальный слой: блокировки, соавторы досок, пост-подборки и "
        "уведомления со ссылкой на доску",
        (
            "create table if not exists user_blocks ("
            "  blocker_id text not null references users(id) on delete cascade,"
            "  blocked_id text not null references users(id) on delete cascade,"
            "  created_at real not null,"
            "  primary key (blocker_id, blocked_id)"
            ")",
            "create index if not exists user_blocks_blocked_idx "
            "on user_blocks (blocked_id)",
            "create table if not exists board_collaborators ("
            "  board_id text not null references boards(id) on delete cascade,"
            "  user_id  text not null references users(id) on delete cascade,"
            "  added_at real not null,"
            "  primary key (board_id, user_id)"
            ")",
            "create index if not exists board_collaborators_user_idx "
            "on board_collaborators (user_id)",
            "alter table boards add column posted_at real",
            "alter table boards add column post_text text not null default ''",
            "alter table notifications add column ref_id text",
        ),
    ),
    Migration(
        "0015-pin-translation",
        "авто-перевод названия и описания пина на русский (локальный OPUS-MT-tiny)",
        (
            # оригинал остаётся в title/description: перевод — отдельный слой,
            # который клиент показывает вместо него с пометкой «переведено»
            "alter table pins add column title_ru text not null default ''",
            "alter table pins add column description_ru text not null default ''",
        ),
    ),
    Migration(
        "0016-ocr-text",
        "распознанный текст с картинки пина (офлайн OCR, шаг ocr)",
        (
            "alter table pins add column ocr_text text not null default ''",
        ),
    ),
]


def applied_versions(conn) -> set[str]:
    rows = conn.execute("select version from schema_migrations").fetchall()
    return {row["version"] for row in rows}


def apply_migrations(conn) -> list[str]:
    """Применить недостающие миграции, вернуть номера применённых.

    Вызывается из db.init_db внутри открытого соединения. Ошибка DDL не роняет
    запуск (та же семантика, что до появления этого модуля), но пишется в лог —
    молча пропустить реальную поломку нельзя.
    """
    conn.execute(
        "create table if not exists schema_migrations ("
        "version text primary key, applied_at real not null)"
    )
    done = applied_versions(conn)
    fresh: list[str] = []
    for migration in MIGRATIONS:
        if migration.version in done:
            continue
        for ddl in migration.statements:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError as exc:
                # «duplicate column» на свежей базе — норма: колонка уже в
                # SCHEMA, а выпуск 0001 повторяет старые alter-шаги. Остальное
                # — настоящая поломка, молча пропускать нельзя.
                if "duplicate column" in str(exc).lower():
                    log.debug("migration %s: %s", migration.version, exc)
                else:
                    log.warning("migration %s: %s (%s)", migration.version, exc, ddl)
            except Exception as exc:
                log.warning("migration %s: %s (%s)", migration.version, exc, ddl)
        conn.execute(
            "insert into schema_migrations (version, applied_at) values (?, ?)",
            (migration.version, time.time()),
        )
        fresh.append(migration.version)
    if fresh:
        log.info("миграции применены: %s", ", ".join(fresh))
    return fresh
