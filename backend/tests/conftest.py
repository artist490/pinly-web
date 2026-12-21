# Тестовый контур Python-бэкенда.
#
# Запуск из каталога web:
#   pip install -r backend/requirements-dev.txt
#   python -m pytest backend/tests -q
#
# Сеть не трогается намеренно: Openverse и эмбеддинги проверяются смоуком в
# браузере, а здесь — только то, что обязано работать и без них (валидация,
# права доступа, каскады, ключи кэша).

import itertools
import os
import tempfile
import uuid

# Каталог данных подменяется ДО импорта приложения: пути вычисляются
# в момент импорта backend.accounts.
os.environ["PINLY_DATA_DIR"] = tempfile.mkdtemp(prefix="pinly-tests-")
# Кэш — отдельно от данных: backend/cache.py уважает PINLY_CACHE_DIR, иначе
# прогон с живой моделью писал бы вектора тестовых пинов в боевой
# .cache/vectors.json (этот файл делит Node-сторона).
os.environ["PINLY_CACHE_DIR"] = tempfile.mkdtemp(prefix="pinly-cache-")
os.environ["PINLY_JWT_SECRET"] = "test-secret-0123456789"
# 600k итераций PBKDF2 на каждый вход — это минута на прогон; в тестах хватает
# минимума, проверяется же логика, а не стойкость хеша.
os.environ["PINLY_PBKDF2_ITERS"] = "1000"
# fsync на каждый коммит на этом диске стоит сотни миллисекунд, а тесты
# делают тысячи коммитов (rate limit теперь тоже пишет в базу). Данные
# тестовые и живут во временном каталоге — durability тут не нужна.
os.environ["PINLY_SQLITE_SYNCHRONOUS"] = "off"
# Панель модерации и сводка закрыты без PINLY_OWNER_EMAIL (fail-closed).
# Тестам нужен доступ к ним, поэтому локальный обход включён явно — ровно тем
# флагом, которым пользуется локальный стенд. Тесты, проверяющие сам гейт,
# убирают его через monkeypatch.
os.environ["PINLY_ALLOW_LOCAL_ADMIN"] = "1"
# Письма не отправляются: код складывается в память процесса (backend/mail.py),
# и фикстура register забирает его оттуда. Сеть в тестах не трогаем.
os.environ["PINLY_MAIL_TRANSPORT"] = "capture"
# Подтверждение почты проверяется явно: PINLY_EMAIL_VERIFICATION=0 из .env.local
# стенда не должен превращать коды в необязательные.
os.environ["PINLY_EMAIL_VERIFICATION"] = "1"
# Фоновые задачи (эмбеддинг, авто-модерация) выполняются прямо в запросе, как
# до появления очереди: тесты асертят эффект сразу после POST, а воркер сделал
# бы это асинхронно и непредсказуемо поздно.
os.environ["PINLY_JOBS_INLINE"] = "1"
# Локальные модели в тестах - по одному потоку: с -n 4 четыре воркера
# с 8-поточным инференсом каждый садят CPU в 100% и душат друг друга.
# Качество в тестах не страдает: потоки влияют только на скорость.
os.environ["RUCLIP_THREADS"] = "1"
os.environ["RAM_TAGGER_THREADS"] = "1"
# RAM++-теггер в тестах выключен: веса лежат в backend/models/ram-plus, и
# иначе каждый тестовый upload получал бы английские авто-теги (и считал бы
# 873-МБ модель), ломая проверки тегов. Тесты шага включают его точечно
# через monkeypatch (test_processing.test_autotags_step_appends_ram_tags).
os.environ["RAM_TAGGER_DIR"] = tempfile.mkdtemp(prefix="pinly-ram-")
os.environ["MODERATION_THREADS"] = "1"
os.environ["TRANSLATE_THREADS"] = "1"
# WB Chat-бот в тестах выключен: .env.local может содержать боевой токен, и
# load_dotenv (setdefault) иначе подхватил бы его в тестовый прогон — тесты
# начали бы ходить в сеть и видеть включённый канал. Тесты канала включают
# его сами через monkeypatch.setenv.
os.environ["PINLY_WBCHAT_ENABLED"] = "0"
os.environ["PINLY_WBCHAT_BOT_TOKEN"] = ""
os.environ["PINLY_WBCHAT_BOT_NAME"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app import app  # noqa: E402
from backend import mail  # noqa: E402

def _png(width: int = 1, height: int = 1) -> bytes:
    """Настоящий PNG без внешних зависимостей: CRC должны сходиться, иначе
    detect_image_ext правомерно отклоняет файл."""
    import struct
    import zlib

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = bytearray()
    for _ in range(height):
        raw.append(0)
        raw += bytes((47, 191, 155)) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


PNG = _png()
# не картинка с расширением .png — классическая подмена типа
FAKE_PNG = b"<html><script>alert(1)</script></html>"


@pytest.fixture(scope="session")
def client():
    """Один клиент на сессию: lifespan (настройка БД и логов) выполняется раз."""
    with TestClient(app) as c:
        yield c


# счётчик на весь прогон: почта должна быть уникальной и между тестами
_counter = itertools.count(1)


@pytest.fixture
def register(client):
    """Фабрика аккаунтов: каждый вызов — новый пользователь и свой cookie-джар."""

    def make(**fields):
        # суффикс на вызов: счётчик свой у каждого xdist-воркера, а база общая
        email = f"user{next(_counter)}-{uuid.uuid4().hex[:8]}@example.test"
        body = {"email": email, "password": "secret12345", "consent": True}
        body.update(fields)
        response = client.post("/api/auth/register", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["verificationRequired"] is True
        # без подтверждения кода сессии нет — доводим поток до конца, как
        # это делает человек; иначе ни одна фикстура user не сработает
        address = str(body["email"]).strip().lower()
        code = mail.last_code(address)
        assert code, f"код подтверждения для {address} не сформирован"
        verified = client.post(
            "/api/auth/verify-email", json={"email": address, "code": code}
        )
        assert verified.status_code == 200, verified.text
        # джар общего клиента чистим: cookies передаются явно в каждом запросе,
        # иначе «анонимный» запрос оказывается авторизованным
        client.cookies.clear()
        return verified

    return make


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    """Счётчики rate-limit (память + таблица rate_limits) общие на весь
    прогон: без сброса тесты, создающие по несколько аккаунтов, ловят 429 от
    регистраций предыдущих тестов. Тест, проверяющий лимит сам, чистит
    счётчики явно до и после через ratelimit.reset()."""
    from backend import ratelimit

    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def user(client, register):
    """Вошедший пользователь по умолчанию (имя пустое — проверка PII)."""
    response = register()
    return {"client": client, "id": response.json()["user"]["id"], "cookies": response.cookies}


def upload(user, content=PNG, filename="a.png", **fields):
    data = {"title": "Тест", "category": "Интерьер", "width": "800", "height": "1200"}
    data.update(fields)
    return user["client"].post(
        "/api/pins",
        files={"file": (filename, content, "image/png")},
        data=data,
        cookies=user["cookies"],
    )
