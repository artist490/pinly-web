# Хранилище Pinly: один SQLite-файл, одна схема, один упорядоченный список
# миграций. Больше нигде соединения не открываются и таблицы не создаются.
#
# Файл живёт в web/.data/accounts.db (переопределяется PINLY_DATA_DIR — этот
# путь подменяют тесты, чтобы не трогать боевую базу). Колонки и таблицы
# переименовывать нельзя: база реальных пользователей уже лежит на диске.

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PINLY_DATA_DIR") or WEB_ROOT / ".data")
DB_PATH = DATA_DIR / "accounts.db"

# durability журнала (pragma synchronous). Читается при импорте: conftest
# успевает выставить переменную до загрузки приложения.
_SQLITE_SYNC_LEVELS = ("off", "normal", "full", "extra")
SYNCHRONOUS = (os.environ.get("PINLY_SQLITE_SYNCHRONOUS") or "full").strip().lower()
if SYNCHRONOUS not in _SQLITE_SYNC_LEVELS:
    raise RuntimeError(
        f"PINLY_SQLITE_SYNCHRONOUS: ожидалось одно из {_SQLITE_SYNC_LEVELS}, получено {SYNCHRONOUS!r}"
    )

# Порядок создания = порядок зависимостей: ссылки users(id) должны существовать
# до таблиц, которые на них ссылаются.
SCHEMA = """
create table if not exists users (
  id            text primary key,
  email         text not null unique,
  password_hash text not null,
  display_name  text not null default '',
  avatar_url    text,
  is_blocked    integer not null default 0,
  -- старые аккаунты считаются подтверждёнными: иначе миграция разлогинила бы
  -- всех, кто завёл его до появления проверки почты
  email_verified integer not null default 1,
  created_at    real not null
);
create table if not exists consent_log (
  id          integer primary key autoincrement,
  user_id     text not null,
  email       text not null,
  kind        text not null,
  doc_version text not null,
  user_agent  text,
  created_at  real not null
);
create table if not exists email_codes (
  id          integer primary key autoincrement,
  user_id     text not null references users(id) on delete cascade,
  email       text not null,
  code_hash   text not null,
  attempts    integer not null default 0,
  created_at  real not null,
  expires_at  real not null,
  consumed_at real
);
create index if not exists email_codes_user_idx on email_codes (user_id, created_at desc);
-- Ссылки сброса пароля: в базе только HMAC токена, срок и признак использования.
create table if not exists password_resets (
  id         integer primary key autoincrement,
  user_id    text not null references users(id) on delete cascade,
  token_hash text not null,
  created_at real not null,
  expires_at real not null,
  used_at    real
);
create index if not exists password_resets_user_idx on password_resets (user_id, created_at desc);
create index if not exists password_resets_hash_idx on password_resets (token_hash);
create table if not exists boards (
  id         text primary key,
  user_id    text not null references users(id) on delete cascade,
  title      text not null,
  created_at real not null,
  is_secret  integer not null default 0
);
create table if not exists board_pins (
  board_id text not null references boards(id) on delete cascade,
  pin_id   text not null,
  pin_data text not null,
  added_at real not null,
  primary key (board_id, pin_id)
);
create table if not exists likes (
  user_id    text not null references users(id) on delete cascade,
  pin_id     text not null,
  created_at real not null,
  primary key (user_id, pin_id)
);
create table if not exists pin_reactions (
  user_id    text not null references users(id) on delete cascade,
  pin_id     text not null,
  kind       text not null,
  created_at real not null,
  primary key (user_id, pin_id, kind)
);
create index if not exists pin_reactions_pin_idx on pin_reactions (pin_id, kind);
create table if not exists pins (
  id          text primary key,
  user_id     text not null references users(id) on delete cascade,
  title       text not null default 'Без названия',
  description text not null default '',
  category    text not null default '',
  tags        text not null default '[]',
  width       integer not null default 800,
  height      integer not null default 1200,
  file        text not null,
  is_hidden   integer not null default 0,
  created_at  real not null
);
create index if not exists pins_user_idx on pins (user_id, created_at desc);
create index if not exists pins_category_idx on pins (category, created_at desc);
create table if not exists pin_slides (
  id          text primary key,
  pin_id      text not null references pins(id) on delete cascade,
  position    integer not null,
  kind        text not null,
  file        text not null default '',
  width       integer not null default 0,
  height      integer not null default 0,
  duration_ms integer not null default 0,
  poster      text not null default '',
  unique (pin_id, position)
);
create index if not exists pin_slides_pin_idx on pin_slides (pin_id, position);
create table if not exists media (
  id         text primary key,
  user_id    text not null references users(id) on delete cascade,
  title      text not null default '',
  width      integer not null default 0,
  height     integer not null default 0,
  file       text not null,
  created_at real not null
);
create index if not exists media_user_idx on media (user_id, created_at desc);
create table if not exists follows (
  follower_id text not null references users(id) on delete cascade,
  followee_id text not null references users(id) on delete cascade,
  created_at  real not null,
  primary key (follower_id, followee_id)
);
create table if not exists comments (
  id         text primary key,
  pin_id     text not null,
  user_id    text not null references users(id) on delete cascade,
  parent_id  text,
  text       text not null,
  created_at real not null
);
create index if not exists comments_pin_idx on comments (pin_id, created_at asc);
create table if not exists comment_likes (
  user_id    text not null references users(id) on delete cascade,
  comment_id text not null,
  created_at real not null,
  primary key (user_id, comment_id)
);
create index if not exists follows_followee_idx on follows (followee_id);
create table if not exists notifications (
  id         text primary key,
  user_id    text not null references users(id) on delete cascade,
  actor_id   text not null references users(id) on delete cascade,
  type       text not null,
  pin_id     text,
  created_at real not null,
  read       integer not null default 0
);
create index if not exists notifications_user_idx on notifications (user_id, created_at desc);
create table if not exists chats (
  id              text primary key,
  created_at      real not null,
  last_message_at real
);
create table if not exists chat_members (
  chat_id      text not null references chats(id) on delete cascade,
  user_id      text not null references users(id) on delete cascade,
  last_read_at real not null default 0,
  primary key (chat_id, user_id)
);
create table if not exists messages (
  id         text primary key,
  chat_id    text not null references chats(id) on delete cascade,
  sender_id  text not null references users(id) on delete cascade,
  kind       text not null,
  text       text,
  pin_id     text,
  pin_data   text,
  created_at real not null
);
create index if not exists messages_chat_idx on messages (chat_id, created_at);
create index if not exists chat_members_user_idx on chat_members (user_id);
create table if not exists communities (
  id          text primary key,
  owner_id    text not null references users(id) on delete cascade,
  title       text not null,
  description text not null default '',
  category    text not null default '',
  is_hidden   integer not null default 0,
  created_at  real not null
);
create index if not exists communities_owner_idx on communities (owner_id, created_at desc);
create index if not exists communities_category_idx on communities (category, created_at desc);
create table if not exists group_members (
  group_id  text not null references communities(id) on delete cascade,
  user_id   text not null references users(id) on delete cascade,
  role      text not null default 'member',
  joined_at real not null,
  primary key (group_id, user_id)
);
create index if not exists group_members_user_idx on group_members (user_id);
create table if not exists group_pins (
  group_id text not null references communities(id) on delete cascade,
  pin_id   text not null,
  pin_data text not null,
  added_by text not null references users(id) on delete cascade,
  added_at real not null,
  primary key (group_id, pin_id)
);
create table if not exists events (
  id       integer primary key autoincrement,
  ts       real not null,
  day      text not null,
  name     text not null,
  visitor  text not null,
  user_id  text,
  board_id text,
  pin_id   text,
  category text,
  ref_host text,
  source   text
);
create index if not exists events_day_name_idx on events (day, name);
create index if not exists events_board_idx on events (board_id, day);
create table if not exists reports (
  id           text primary key,
  reporter_id  text references users(id) on delete cascade,
  target_type  text not null,
  target_id    text not null,
  reason       text not null,
  status       text not null default 'open',
  created_at   real not null,
  auto_review  integer not null default 0,
  detail       text
);
create index if not exists reports_status_idx on reports (status, created_at desc);
create table if not exists qr_logins (
  token       text primary key,
  user_id     text references users(id) on delete cascade,
  approve_url text,
  user_agent  text,
  ip          text,
  created_at  real not null,
  expires_at  real not null,
  approved_at real,
  claimed_at  real
);
create index if not exists qr_logins_expiry_idx on qr_logins (expires_at);
-- Общий счётчик частоты: нужен, когда backend работает в несколько воркеров.
create table if not exists rate_limits (
  bucket text not null,
  ts     real not null
);
create index if not exists rate_limits_bucket_idx on rate_limits (bucket, ts);
-- Настройки уведомлений: выключенный тип не создаётся вовсе. Строки нет —
-- тип включён (дефолт), поэтому таблица хранит только отказы и не требует
-- заполнения при регистрации.
create table if not exists notification_prefs (
  user_id  text not null references users(id) on delete cascade,
  ntype    text not null,
  enabled  integer not null default 1,
  primary key (user_id, ntype)
);
"""

# Колонки, появившиеся после первой версии базы. Порядок = порядок применения:
# старый файл .data обновляется шаг за шагом, а «колонка уже есть» — норма.
MIGRATIONS = (
    "alter table users add column avatar_url text",
    "alter table boards add column is_secret integer not null default 0",
    "alter table pins add column source_url text",
    "alter table media add column external_url text",
    "alter table events add column source text",
    "alter table comments add column parent_id text",
    "alter table pins add column is_hidden integer not null default 0",
    "alter table users add column is_blocked integer not null default 0",
    # номер поколения сессий: растёт при выходе и бане, старые токены перестают
    # совпадать с ним и больше не открывают ничего (deps.session_revoked)
    "alter table users add column session_version integer not null default 0",
    # авто-модерация пинов: жалоба от системы (reporter_id=NULL) помечается
    # флагом auto_review, пояснение вердикта уходит в detail
    "alter table reports add column auto_review integer not null default 0",
    "alter table reports add column detail text",
    # адрес подтверждения хранится в самой заявке: картинку QR отдаёт отдельный
    # GET без тела запроса, и восстановить из него origin браузера неоткуда
    "alter table qr_logins add column approve_url text",
    # подтверждение почты: у старых аккаунтов default=1, новый register()
    # вставляет 0 явно и выдаёт сессию только после verify-email
    "alter table users add column email_verified integer not null default 1",
    # контекст QR-запроса: телефон показывает, чей браузер просит вход, —
    # это и есть защита от подмены QR на фишинговой странице
    "alter table qr_logins add column user_agent text",
    "alter table qr_logins add column ip text",
)

# Индексы по свежедобавленным колонкам: в SCHEMA их ставить нельзя — на старой
# базе таблица уже существует, «create table if not exists» её пропустит, и
# индекс по отсутствующей колонке уронит запуск до применения миграций.
POST_MIGRATIONS = (
    "create index if not exists comments_parent_idx on comments (parent_id)",
)


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    """Одно соединение на запрос: с коммитом по успеху, откатом по ошибке
    и — обязательно — закрытием. Вариант без finally коммитил, но соединение не
    закрывал, и файловые дескрипторы текли на каждый запрос.

    WAL + busy_timeout: читатель не ждёт писателя, а параллельная запись
    получает retry вместо «database is locked».
    """
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma foreign_keys = on")
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma busy_timeout = 5000")
    # durability журнала: FULL по умолчанию (падение процесса не теряет
    # зафиксированные записи). На медленном диске fsync стоит сотни
    # миллисекунд на каждый запрос с записью — тестовый контур и локальный
    # стенд выключают его через PINLY_SQLITE_SYNCHRONOUS=off/normal.
    conn.execute(f"pragma synchronous = {SYNCHRONOUS}")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Создать каталог, таблицы и доснять недостающие колонки.
    Вызывается один раз при сборке приложения."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connection() as conn:
        conn.executescript(SCHEMA)
        for ddl in MIGRATIONS:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError:
                pass  # колонка уже есть
        for ddl in POST_MIGRATIONS:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError:
                pass  # индекс уже есть
