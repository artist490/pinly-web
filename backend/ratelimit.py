# Защита от автоматизации: брутфорс входа, спам записи, частота событий.
#
# Счётчики входа, QR и почтовых кодов живут в SQLite: Next может поднять
# несколько воркеров uvicorn, и лимит в памяти каждого означал бы «в N раз
# больше попыток». Горячие публичные действия (лайки, события, SEO) остаются
# в памяти процесса: они не защищают секреты, а лишняя запись в базу на каждый
# клик только мешает.

import os
import time

from fastapi import HTTPException, Request

from .db import connection

# --- счётчик попыток ---

# Ключ бакета — "action:ip" или "поле:значение"; этот словарь — только для
# горячих путей. Тесты чистят состояние через reset().
_attempts: dict[str, list[float]] = {}
_MAX_TRACKED_BUCKETS = 10_000

# Бакеты, где ошибка лимита защищает секрет (пароль, код, QR-токен), поэтому
# счётчик обязан быть общим для всех процессов. Горячие публичные действия
# (лайки, реакции, события, SEO) тоже перенесены в SQLite: иначе при нескольких
# воркерах у каждого свой счётчик, и лимит умножается на число воркеров.
_SHARED_PREFIXES = (
    "auth",
    "qr-",
    "verify-email:",
    "resend-email:",
    "forgot-email:",
    "like",
    "reaction",
    "ev",
    "seo",
)


def disabled() -> bool:
    """PINLY_DISABLE_RATE_LIMIT=1 выключает счётчики целиком.

    Нужен тестовому контуру: Playwright создаёт доски и комментирует с одного
    адреса десятки раз за прогон, и лимит «не спамь» начинает отбивать
    легитимные запросы — тесты падают по причине, не связанной с проверкой.
    В проде флаг не ставят; читать env при каждом вызове, чтобы тест мог его
    переключить без перезапуска.
    """
    return os.environ.get("PINLY_DISABLE_RATE_LIMIT") == "1"


def _shared(bucket: str) -> bool:
    return bucket.startswith(_SHARED_PREFIXES)


def _memory_limit(bucket: str, limit: int, window_s: float) -> None:
    now = time.time()
    hits = [t for t in _attempts.get(bucket, []) if now - t < window_s]
    if len(hits) >= limit:
        raise HTTPException(429, "too many attempts")
    hits.append(now)
    _attempts[bucket] = hits
    if len(_attempts) > _MAX_TRACKED_BUCKETS:  # словарь не растёт бесконечно
        for key in [k for k, v in _attempts.items() if now - v[-1] > window_s]:
            _attempts.pop(key, None)


_last_prune = 0.0


def _shared_limit(bucket: str, limit: int, window_s: float) -> None:
    """Счётчик в SQLite: один и тот же для всех воркеров и после перезапуска.

    Между count и insert возможна гонка двух процессов — она даёт максимум
    одну лишнюю попытку, что для брутфорса несущественно.
    """
    global _last_prune
    now = time.time()
    exceeded = False
    with connection() as conn:
        conn.execute(
            "delete from rate_limits where bucket = ? and ts < ?",
            (bucket, now - window_s),
        )
        if now - _last_prune > 3600:
            # старые бакеты, к которым больше не обращаются, не копим вечно
            conn.execute("delete from rate_limits where ts < ?", (now - 86400,))
            _last_prune = now
        count = conn.execute(
            "select count(*) from rate_limits where bucket = ?", (bucket,)
        ).fetchone()[0]
        if count >= limit:
            exceeded = True
        else:
            conn.execute(
                "insert into rate_limits (bucket, ts) values (?, ?)", (bucket, now)
            )
    if exceeded:
        raise HTTPException(429, "too many attempts")


def _rate_limit(bucket: str, limit: int, window_s: float) -> None:
    if disabled():
        return
    if _shared(bucket):
        _shared_limit(bucket, limit, window_s)
    else:
        _memory_limit(bucket, limit, window_s)


def rate_limit(request: Request, action: str, limit: int = 20, window_s: float = 300.0) -> None:
    """Ограничить частоту действия action для этого клиента."""
    _rate_limit(f"{action}:{client_ip(request)}", limit, window_s)


def rate_limit_key(bucket: str, limit: int, window_s: float) -> None:
    """Лимит по собственному ключу, а не по адресу клиента.

    Нужен для входа: за прокси у всех один IP, и лимит по адресу одинаково
    бьёт по своим и по чужим — 20 неверных пар блокируют вход всем на пять
    минут. Счётчик по e-mail ограничивает перебор конкретного аккаунта и не
    задевает остальных. Оба лимита работают одновременно.
    """
    _rate_limit(bucket, limit, window_s)


def reset() -> None:
    """Сбросить все счётчики — только для тестов."""
    _attempts.clear()
    with connection() as conn:
        conn.execute("delete from rate_limits")


# --- адрес клиента ---

def client_ip(request: Request) -> str:
    # X-Forwarded-For пишет клиент: доверять ему можно только за своим прокси
    # (PINLY_TRUST_PROXY), иначе лимиты обходятся одной строчкой в curl.
    # Берём последнее значение — его добавляет наш прокси, а не атакующий.
    if os.environ.get("PINLY_TRUST_PROXY"):
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "?"
