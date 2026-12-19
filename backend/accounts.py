# Учётные записи Pinly: пароли (PBKDF2) и таблица users с журналом согласий.
#
# Сессия (JWT + кука) — в session.py, частота действий — в ratelimit.py.
#
# Самодостаточная замена Supabase GoTrue для локальной работы и VPS:
# SQLite (web/.data/accounts.db), пароли — PBKDF2-HMAC-SHA256 (stdlib),
# сессия — JWT HS256 в httpOnly-cookie `pinly_session` (30 дней).
# Фронтенд ходит на те же пути через прокси Next.js (rewrites в
# next.config.ts), поэтому cookie ставится для домена сайта — CORS не нужен.
#
# Маршрутов здесь нет: HTTP — в routers/auth.py.
#

import functools
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import time
import uuid

from fastapi import HTTPException

from . import imageops
from .db import connection
from .images import detect_image_ext
from .session import signing_secret
from .uploads import basename, discard, new_filename, public_url, write

log = logging.getLogger("pinly.accounts")

# 600k итераций — рабочий компромисс для прода; в тестах переопределяется
# через PINLY_PBKDF2_ITERS, иначе прогон съедает минуту только на хеширование
PBKDF2_ITERS = int(os.environ.get("PINLY_PBKDF2_ITERS", "600000"))
MAX_AVATAR_BYTES = 3 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PRIVACY_VERSION = "1.0"



# --- пароли ---

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return f"pbkdf2_sha256${PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


@functools.lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(16))


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, digest_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters)
        )
        return hmac.compare_digest(dk.hex(), digest_hex)
    except (ValueError, TypeError):
        return False

# --- таблица users ---

def register(
    email: str, password: str, display_name: str, consent: bool, user_agent: str | None
) -> sqlite3.Row:
    """Нормализовать ввод, проверить его и завести аккаунт с согласием (152-ФЗ).

    Строки ошибок и коды — часть контракта клиента, поэтому проверка здесь,
    а не в pydantic-модели: 400 вместо 422.
    """
    address = email.strip().lower()
    if not EMAIL_RE.match(address):
        raise HTTPException(400, "invalid_email")
    if len(password) < 8:
        raise HTTPException(400, "weak_password")
    if not consent:
        # 152-ФЗ: без явного согласия аккаунт не создаём
        raise HTTPException(400, "consent_required")

    user_id = str(uuid.uuid4())
    now = time.time()
    password_hash = hash_password(password)
    name = display_name.strip()[:60]
    verified = 0 if verification_required() else 1
    try:
        with connection() as conn:
            existing = conn.execute(
                "select id, email_verified from users where email = ?", (address,)
            ).fetchone()
            if existing is not None and (existing["email_verified"] or verified):
                raise HTTPException(409, "email_taken")
            if existing is not None:
                # Неподтверждённый аккаунт — ещё не аккаунт: адрес мог занять
                # кто угодно до владельца почты. Даём перезаписать пароль и
                # имя; доступ всё равно откроет только код из письма.
                user_id = existing["id"]
                # старый код гасим: новый владелец пароля должен получить
                # своё письмо, а не ждать минутный интервал чужой отправки
                conn.execute(
                    "delete from email_codes where user_id = ? and consumed_at is null",
                    (user_id,),
                )
                conn.execute(
                    "update users set password_hash = ?, display_name = ?, email_verified = ?"
                    " where id = ?",
                    (password_hash, name, verified, user_id),
                )
            else:
                conn.execute(
                    # email_verified=0: сессию выдаст только подтверждение кода
                    # (routers/auth.py), иначе чужой адрес можно занять без доступа к нему
                    "insert into users (id, email, password_hash, display_name, email_verified, created_at)"
                    " values (?, ?, ?, ?, ?, ?)",
                    (user_id, address, password_hash, name, verified, now),
                )
            conn.execute(
                "insert into consent_log (user_id, email, kind, doc_version, user_agent, created_at) values (?, ?, ?, ?, ?, ?)",
                (user_id, address, "signup", PRIVACY_VERSION, user_agent, now),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "email_taken")
    return user_by_id(user_id)  # type: ignore[return-value]


def email_verification_required() -> bool:
    """Нужен ли код из письма при регистрации и входе.

    PINLY_EMAIL_VERIFICATION=0 отключает его — для стенда без настроенной
    почты. Как и остальные локальные обходы, флаг не действует в production.

    Но если ключ почтового сервиса (Brevo) не задан, подтверждение
    пропускается и в production: код некому отправить, и требовать его
    бессмысленно — регистрация сразу выдаёт сессию, а адрес считается
    подтверждённым. Исключение — явный локальный транспорт
    (log/dev/capture): он доставляет код без ключа, поэтому стенд, e2e
    и тесты продолжают ходить по коду, как раньше.
    """
    from . import mail

    if not mail.configured() and not mail.explicit_local():
        return False
    if os.environ.get("PINLY_ENV", "").strip().lower() == "production":
        return True
    return os.environ.get("PINLY_EMAIL_VERIFICATION", "1").strip() != "0"


def verification_required() -> bool:
    """Нужно ли подтверждение до выдачи сессии (код из письма ИЛИ привязка
    WB Chat-бота). Каждая проверка по отдельности может быть выключена
    (PINLY_EMAIL_VERIFICATION=0, бот выключен) — гейт всё равно срабатывает,
    если включён хотя бы один канал. Отвечает на «до чего допускать аккаунт».
    """
    if email_verification_required():
        return True
    from . import wbchat

    return wbchat.enabled()


def mark_verified(user_id: str) -> None:
    """Считать адрес подтверждённым (без письма)."""
    with connection() as conn:
        conn.execute("update users set email_verified = 1 where id = ?", (user_id,))


def login(email: str, password: str) -> sqlite3.Row:
    """Проверить пару адрес/пароль; нет её — 401 bad_credentials.
    Заблокированный модератором аккаунт не входит."""
    row = user_by_email(email.strip().lower())
    # Без записи тоже считаем PBKDF2: иначе ответ быстрее для незарегистрированного
    # адреса, и по времени можно проверить, есть ли аккаунт.
    stored = row["password_hash"] if row is not None else _dummy_hash()
    if not verify_password(password, stored) or row is None:
        raise HTTPException(401, "bad_credentials")
    if row["is_blocked"]:
        raise HTTPException(403, "account blocked")
    return row


def change_password(user: sqlite3.Row, old_password: str, new_password: str) -> None:
    """Смена пароля вошедшим пользователем.

    Старый пароль обязателен: кука может быть угнана (XSS-сосед, общий
    компьютер), и без неё угонщик сменил бы пароль и выгнал владельца.
    Ошибки — машинные коды: 400 weak_password / bad_credentials. Именно 400,
    а не 401: фронт трактует 401 от любого эндпоинта как «сессия протухла» и
    разлогинивает — неверный старый пароль не должен выкидывать из аккаунта.
    """
    if not verify_password(old_password, user["password_hash"]):
        raise HTTPException(400, "bad_credentials")
    if len(new_password) < 8:
        raise HTTPException(400, "weak_password")
    with connection() as conn:
        conn.execute(
            "update users set password_hash = ? where id = ?",
            (hash_password(new_password), user["id"]),
        )
    # пароль сменился — все прежние сессии (возможно, украденные) больше
    # не действительны: текущая сессия перелогинивается заново
    revoke_sessions(user["id"])


def users_by_ids(conn: sqlite3.Connection, user_ids: list[str]) -> dict[str, sqlite3.Row]:
    """Профили списком одним запросом — карточки пинов строятся пакетом."""
    if not user_ids:
        return {}
    placeholders = ",".join("?" * len(user_ids))
    rows = conn.execute(
        f"select * from users where id in ({placeholders})", user_ids
    ).fetchall()
    return {row["id"]: row for row in rows}


def user_by_id(user_id: str) -> sqlite3.Row | None:
    with connection() as conn:
        return conn.execute("select * from users where id = ?", (user_id,)).fetchone()


def user_by_email(email: str) -> sqlite3.Row | None:
    with connection() as conn:
        return conn.execute("select * from users where email = ?", (email,)).fetchone()


def user_row(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    """Тот же поиск по готовому соединению — внутри чужой транзакции."""
    return conn.execute("select * from users where id = ?", (user_id,)).fetchone()


def rename_user(user_id: str, display_name: str) -> sqlite3.Row:
    name = display_name.strip()[:60]
    with connection() as conn:
        conn.execute("update users set display_name = ? where id = ?", (name, user_id))
        return user_row(conn, user_id)  # type: ignore[return-value]


def replace_avatar(user: sqlite3.Row, content: bytes) -> sqlite3.Row:
    """Сохранить картинку аватара и забыть старый файл.

    Тип берётся из сигнатуры байтов, а не из имени файла: под видом .png не
    должна пройти разметка, которую потом отдаёт наш домен. Дальше картинка
    ужимается до 512 px и теряет EXIF — витрина большего не просит.
    """
    if len(content) > MAX_AVATAR_BYTES:
        raise HTTPException(413, "avatar too large (max 3 MB)")
    ext = detect_image_ext(content)
    if ext is None:
        raise HTTPException(400, "unsupported file type (jpg/png/webp)")
    # 3 МБ исходника превращаются в ~30 КБ WebP без EXIF: аватар виден в
    # каждом списке и каждом ответе API, поэтому платим ресайзом один раз
    content, ext = imageops.normalize(content, imageops.AVATAR_MAX_SIDE)
    filename = write(new_filename(ext), content)
    try:
        with connection() as conn:
            conn.execute(
                "update users set avatar_url = ? where id = ?",
                (public_url(filename), user["id"]),
            )
            updated = user_row(conn, user["id"])
    except Exception:
        # профиль не переключился на новый файл — не оставляем его на диске
        discard(filename)
        raise
    # старый аватар удаляем только после того, как новый файл записан и
    # ссылка в базе обновлена: сбой нового не должен ломать текущий аватар
    if user["avatar_url"]:
        discard(basename(user["avatar_url"]))
    return updated  # type: ignore[return-value]


def delete_avatar(user: sqlite3.Row) -> None:
    if user["avatar_url"]:
        discard(basename(user["avatar_url"]))


def pseudonymise_consent(conn: sqlite3.Connection, user_id: str, email: str) -> None:
    """Заменить открытый email в журнале согласий необратимой меткой.

    Факт согласия (версия документа, UA, дата) остаётся: иначе «удалите мои
    данные» стирает и доказательство, что человек его давал. Открытый адрес
    при этом уходить обязан — после удаления аккаунта обрабатывать его ПД
    больше не на чём. Хеш с HMAC на секрет подписи: без секрета списка
    «email -> метка» не построить.
    """
    digest = hmac.new(signing_secret(), email.strip().lower().encode("utf-8"), hashlib.sha256)
    conn.execute(
        "update consent_log set email = ? where user_id = ?",
        (f"sha256:{digest.hexdigest()[:32]}", user_id),
    )


def remove_user(conn: sqlite3.Connection, user_id: str) -> None:
    """Удалить строку аккаунта; каскадом уходят его пины, доски, лайки,
    подписки, комментарии, уведомления и участия в чатах. Порядок чистки
    сиротских ссылок — в erasure.py."""
    conn.execute("delete from users where id = ?", (user_id,))


def revoke_sessions(user_id: str) -> None:
    """Поднять поколение сессий: выданные токены перестают совпадать с базой
    (deps.session_revoked) и больше ничего не открывают.

    Вызывается на выходе и на бане. Смена пароля обязана звать эту же функцию,
    когда такой эндпоинт появится, — иначе украденная кука переживёт смену
    пароля.
    """
    with connection() as conn:
        conn.execute(
            "update users set session_version = session_version + 1 where id = ?", (user_id,)
        )


# --- карточка пользователя ---

def user_json(row: sqlite3.Row) -> dict:
    # deps импортирует accounts, поэтому здесь импорт на месте вызова —
    # иначе круг: при старте приложения оба модуля нужны друг другу
    from . import deps

    return {
        "id": row["id"],
        "email": row["email"],
        "displayName": row["display_name"],
        "avatarUrl": row["avatar_url"],
        # фронту важно знать, показывать ли ссылку на панель модерации;
        # неподтверждённый адрес владельца админом не считается — иначе
        # первый занявший его получал бы права до проверки почты
        "isAdmin": deps.is_admin_email(row["email"]) and bool(row["email_verified"]),
        "createdAt": int(row["created_at"] * 1000),
    }
