# Валидация ввода и раздача чужих байтов: то, что должно быть закрыто на замок.

import socket

from backend import ratelimit

from conftest import FAKE_PNG, PNG, upload


def test_upload_rejects_fake_image_by_signature(client, user):
    """Расширение и Content-Type присылает клиент — верим только сигнатуре."""
    response = upload(user, content=FAKE_PNG, filename="evil.png")
    assert response.status_code == 400
    assert "unsupported file type" in response.text


def test_upload_names_file_by_signature_not_by_client(client, user):
    response = upload(user, content=PNG, filename="название-от-клиента.jpg")
    assert response.status_code == 200
    source = response.json()["pin"]["sourceUrl"]
    # имя генерирует сервер, расширение — из содержимого файла
    assert source.endswith(".png")
    assert "клиент" not in source


def test_uploads_are_served_with_nosniff(client, user):
    source = upload(user, content=PNG).json()["pin"]["sourceUrl"]
    response = client.get(source)
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith("inline")


def test_img_proxy_blocks_lookalike_hosts(client):
    """Раньше пропускало evil-flickr.com: allowlist матчил конец строки."""
    # чужой хост, хост-двойник и не-https: ничего из этого не проксируется
    for url in (
        "https://evil-flickr.com/a.jpg",
        "https://notupload.wikimedia.org/x.png",
        "https://example.com/a.jpg",
    ):
        assert client.get("/api/img/download", params={"u": url}).status_code == 403, url
    assert client.get("/api/img/download", params={"u": "http://staticflickr.com/a.jpg"}).status_code == 400


def test_public_pin_payload_has_no_email(client, register):
    """Локальная часть e-mail — персональные данные, а страница пина публична."""
    response = register(display_name="")
    email = response.json()["user"]["email"]
    cookies = {"pinly_session": response.cookies["pinly_session"]}
    created = client.post(
        "/api/pins",
        files={"file": ("a.png", PNG, "image/png")},
        data={"title": "Пин без имени", "category": "Интерьер", "width": "800", "height": "1200"},
        cookies=cookies,
    )
    pin_id = created.json()["pin"]["id"]
    anonymous = client.get(f"/api/pin/{pin_id}")
    assert anonymous.status_code == 200
    assert email not in anonymous.text
    assert email.split("@")[0] not in anonymous.text
    # пользователя без имени показывает как «Пользователь»
    assert anonymous.json()["author"] == "Пользователь"


def test_comments_do_not_expose_email(client, register, user):
    author = register(display_name="Комментатор")
    pin = upload(user, content=PNG).json()["pin"]
    email = author.json()["user"]["email"]
    client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "есть вопрос"},
        cookies={"pinly_session": author.cookies["pinly_session"]},
    )
    listing = client.get(f"/api/pin/{pin['id']}/comments")
    assert email not in listing.text
    assert listing.json()["comments"][0]["author"]["name"] == "Комментатор"


def test_board_pin_payload_is_validated(client, user):
    """В доску кладём только карточку пина: кривой JSON ломает её отрисовку
    надолго, а чинить потом нечем."""
    board = client.post("/api/boards", json={"title": "Доска"}, cookies=user["cookies"]).json()[
        "board"
    ]["id"]
    mismatch = client.put(
        f"/api/boards/{board}/pins/pin-9",
        json={"id": "pin-другой", "title": "Пин", "width": 800, "height": 1200},
        cookies=user["cookies"],
    )
    assert mismatch.status_code == 400
    no_size = client.put(
        f"/api/boards/{board}/pins/pin-9",
        json={"id": "pin-9", "title": "Пин"},
        cookies=user["cookies"],
    )
    assert no_size.status_code == 400
    ok = client.put(
        f"/api/boards/{board}/pins/pin-9",
        json={"id": "pin-9", "title": "Пин", "width": 800, "height": 1200},
        cookies=user["cookies"],
    )
    assert ok.status_code == 204


def test_media_from_url_rejects_internal_addresses(client, user, monkeypatch):
    """Медиатека принимает «ссылку с любого хостинга» — значит проверка одна:
    адрес не должен смотреть внутрь сети (петбэк, приватные подсети, метаданные
    облака) и протокол обязан быть https."""
    # Нерезолвящийся хост на Windows из-за таймаутов DNS съедает секунды.
    # Подменяем резолвер: для теста важно, что ошибка резолва даёт 400,
    # а не куда реально ходит машина.
    def fail_resolve(host, port, **_):
        raise socket.gaierror(11001, "getaddrinfo failed")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolve)
    for url in (
        "http://example.test/a.png",
        "https://127.0.0.1/a.png",
        "https://localhost:8000/api/boards",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/a.png",
        "https://[::1]/a.png",
    ):
        response = client.post(
            "/api/media/url",
            json={"url": url, "title": "т", "width": 800, "height": 1200},
            cookies=user["cookies"],
        )
        assert response.status_code == 400, (url, response.status_code, response.text)


def test_media_redirect_target_checked_like_the_first_url(monkeypatch):
    """302 — главный обход любой проверки хостов: наружу выглядит разрешённый
    адрес, а ведёт на 127.0.0.1. Цель редиректа обязана пройти тот же фильтр."""
    import asyncio

    from fastapi import HTTPException

    from backend import fetching as module

    checked: list[str] = []

    def fake_resolve(url: str) -> tuple[str, str, str]:
        checked.append(url)
        if not url.startswith("https://good.test"):
            raise HTTPException(400, "address not allowed")
        return "good.test", "93.184.216.34", url

    class _Stream:
        status_code = 302
        headers = {"location": "http://127.0.0.1:8000/api/boards"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Client:
        def stream(self, method: str, url: str, **kwargs):
            return _Stream()

    monkeypatch.setattr(module, "resolve", fake_resolve)
    try:
        asyncio.run(module.fetch_capped(_Client(), "https://good.test/a.png"))
    except HTTPException as err:
        assert err.status_code == 400
    else:
        raise AssertionError("редирект внутрь сети прошёл")
    # проверены оба адреса: заявленный клиентом и тот, куда повёл 302
    assert len(checked) == 2, checked


def test_media_fetch_connects_to_the_validated_ip(monkeypatch):
    """DNS rebinding: между проверкой и запросом имя может переехать на
    127.0.0.1. Поэтому запрос идёт на проверенный IP, а домен остаётся только
    в Host и SNI — TLS и виртуальный хост не ломаются."""
    import asyncio

    from backend import fetching as module

    seen: list[tuple[str, dict]] = []

    class _Ok:
        status_code = 200
        headers: dict[str, str] = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def aiter_bytes(self, size: int):
            yield b"ok"

    class _Client:
        def stream(self, method: str, url: str, **kwargs):
            seen.append((url, kwargs))
            return _Ok()

    monkeypatch.setattr(
        module, "resolve", lambda url: ("cdn.test", "93.184.216.34", "https://cdn.test/a.png")
    )
    content = asyncio.run(module.fetch_capped(_Client(), "https://cdn.test/a.png"))
    assert content == b"ok"
    url, kwargs = seen[0]
    # в адресе соединения нет имени, которое можно перерезолвить
    assert url == "https://93.184.216.34/a.png"
    assert kwargs["headers"]["Host"] == "cdn.test"
    assert kwargs["extensions"]["sni_hostname"] == "cdn.test"



def test_media_rejects_non_443_port():
    """Публичный хост на нестандартном порту — обходной путь во внутренний
    сервис на том же IP; для картинки порт 443 достаточно."""
    from fastapi import HTTPException

    from backend import fetching as fetching_module

    try:
        fetching_module.resolve("https://example.test:8443/a.png")
    except HTTPException as err:
        assert err.status_code == 400
    else:
        raise AssertionError("нестандартный порт прошёл")


def test_login_rate_limit(client, register):
    """Брутфорс пароля должен упираться в лимит, а не перебирать бесконечно."""
    ratelimit.reset()  # счётчик в памяти: тесты не должны мешать друг другу
    email = register().json()["user"]["email"]
    codes = [
        client.post(
            "/api/auth/login", json={"email": email, "password": "не-тот-пароль"}
        ).status_code
        for _ in range(25)
    ]
    assert 401 in codes
    assert 429 in codes, codes
    ratelimit.reset()


def test_auth_rate_limit_is_shared_through_the_database(client, register):
    """Счётчики входа лежат в SQLite: очистка памяти (как при рестарте воркера
    или втором процессе) не должна снимать блокировку после перебора."""
    ratelimit.reset()
    email = register().json()["user"]["email"]
    codes = [
        client.post(
            "/api/auth/login", json={"email": email, "password": "не-тот-пароль"}
        ).status_code
        for _ in range(25)
    ]
    assert 429 in codes, codes
    ratelimit._attempts.clear()  # имитируем второй воркер с пустой памятью
    blocked = client.post(
        "/api/auth/login", json={"email": email, "password": "не-тот-пароль"}
    )
    assert blocked.status_code == 429, blocked.text
    ratelimit.reset()


def test_like_rate_limit_caps_notification_spam(client, user, monkeypatch):
    """Каждый лайк пишет уведомление владельцу пина. Без потолка «лайк» — это
    не вежливость, а канал доставки: им можно забросать уведомлениями кого
    угодно. Проверяем, что серия упирается в 429, а не уходит в столбик."""
    from backend.routers import likes as likes_router

    # прод-лимит 300: на его проверку ушло бы 300 запросов. Суть теста —
    # упор в потолок, а не конкретное число.
    monkeypatch.setattr(likes_router, "LIKE_RATE_LIMIT", 20)
    ratelimit.reset()
    codes = [client.put("/api/likes/pin-spam", cookies=user["cookies"]).status_code for _ in range(25)]
    assert codes[0] == 204
    assert 429 in codes, "лимит лайков не сработал"
    # и снятие лайка в том же бакете: переключение туда-сюда не должно
    # обнулять счётчик
    assert client.delete("/api/likes/pin-spam", cookies=user["cookies"]).status_code == 429
    ratelimit.reset()


def test_rate_limit_can_be_switched_off_for_test_contour(client, register, monkeypatch):
    """Под PINLY_DISABLE_RATE_LIMIT=1 живёт e2e-контур: смоук создаёт доски и
    комментирует десятки раз с одного адреса. Провераем обе стороны, чтобы
    флаг не выключил лимиты и в проде, и чтобы тесты не проверяли воздух."""
    ratelimit.reset()
    email = register().json()["user"]["email"]
    monkeypatch.setenv("PINLY_DISABLE_RATE_LIMIT", "1")
    codes = [
        client.post("/api/auth/login", json={"email": email, "password": "не-тот-пароль"}).status_code
        for _ in range(25)
    ]
    assert 429 not in codes, codes
    # флаг снят — счётчик пуст (пока он был включён, попытки не записывались),
    # дальше лимит работает как обычно
    monkeypatch.delenv("PINLY_DISABLE_RATE_LIMIT")
    assert client.post("/api/auth/login", json={"email": email, "password": "не-тот"}).status_code == 401
    ratelimit.reset()
