# Регрессии исправлений аудита (пакет A): права владельца/сессий, раздача
# файлов скрытых пинов, стирание аккаунта, сиротские файлы, теги, from-url,
# sync-обработка при выключенных джобах, аватар, реакции/вкус и nopin/IPv6.

import asyncio
import socket
import sqlite3
import uuid

import pytest
from fastapi import HTTPException

from conftest import FAKE_PNG, PNG, upload

from backend import accounts, erasure, fetching, pagereader, pins, uploads
from backend.db import DB_PATH, connection
from backend.embeddings import store as vector_store
from backend.routers import pins as pins_router


def db(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _owner_email(monkeypatch):
    email = f"owner-{uuid.uuid4().hex[:8]}@example.test"
    monkeypatch.setenv("PINLY_OWNER_EMAIL", email)
    monkeypatch.delenv("PINLY_ENV", raising=False)
    return email


# --- B1: require_owner/require_admin проверяют сессию и бан ---


def test_b1_owner_gates_reject_revoked_session(client, register, monkeypatch):
    email = _owner_email(monkeypatch)
    owner = register(email=email, display_name="Владелец")
    token = owner.cookies["pinly_session"]
    assert client.get("/api/admin/overview", cookies=owner.cookies).status_code == 200
    assert client.get("/api/ev/summary", cookies=owner.cookies).status_code == 200

    assert client.post("/api/auth/logout", cookies=owner.cookies).status_code == 200
    old = {"pinly_session": token}
    assert client.get("/api/admin/overview", cookies=old).status_code == 401
    assert client.get("/api/ev/summary", cookies=old).status_code == 401


def test_b1_owner_gates_reject_blocked_owner(client, register, monkeypatch):
    email = _owner_email(monkeypatch)
    owner = register(email=email, display_name="Владелец")
    with connection() as conn:
        conn.execute("update users set is_blocked = 1 where id = ?", (owner.json()["user"]["id"],))
    assert client.get("/api/admin/overview", cookies=owner.cookies).status_code in (401, 403)
    assert client.get("/api/ev/summary", cookies=owner.cookies).status_code in (401, 403)


# --- B2: файл скрытого опубликованного пина не отдаётся анонимно ---


def test_b2_hidden_published_pin_file_is_not_public(client, register, monkeypatch):
    owner_email = _owner_email(monkeypatch)
    owner = register(email=owner_email, display_name="Владелец")
    author = register(display_name="Автор")
    pin = upload({"client": client, "cookies": author.cookies}).json()["pin"]
    with connection() as conn:
        conn.execute(
            "update pins set status = 'published', is_hidden = 1 where id = ?",
            (pin["id"],),
        )
    url = pin["sourceUrl"]
    assert client.get(url).status_code == 404
    assert client.get(url, cookies=author.cookies).status_code == 200
    assert client.get(url, cookies=owner.cookies).status_code == 200
    stranger = register()
    assert client.get(url, cookies=stranger.cookies).status_code == 404


# --- B3: стирание аккаунта удаляет файлы legacy-пинов и векторы скрытых ---


def test_b3_erasure_removes_hidden_legacy_pin_files_and_vectors(client, register):
    account = register()
    user_id = account.json()["user"]["id"]
    cookies = {"pinly_session": account.cookies["pinly_session"]}
    pin = upload({"client": client, "cookies": cookies}).json()["pin"]
    name = uploads.basename(pin["sourceUrl"])
    assert uploads.exists(name)
    # legacy-пин без pin_slides, скрытый и отклонённый
    with connection() as conn:
        conn.execute("delete from pin_slides where pin_id = ?", (pin["id"],))
        conn.execute(
            "update pins set status = 'rejected', is_hidden = 1 where id = ?",
            (pin["id"],),
        )
    vector_store.upsert({"id": pin["id"], "title": "legacy"}, [0.1, 0.2], "text")
    assert vector_store.vector_of(pin["id"]) is not None
    try:
        erasure.erase_account(accounts.user_by_id(user_id))
        assert not uploads.exists(name)
        assert vector_store.vector_of(pin["id"]) is None
    finally:
        vector_store.items.clear()


# --- B4: частичный сбой мультизагрузки не оставляет сиротских файлов ---


def test_b4_partial_multiupload_failure_leaves_no_orphans(client, user):
    uploads.ensure_dir()
    before = {p.name for p in uploads.UPLOADS_DIR.iterdir() if p.is_file()}
    response = client.post(
        "/api/pins",
        files=[
            ("files", ("a.png", PNG, "image/png")),
            ("files", ("b.png", FAKE_PNG, "image/png")),
        ],
        data={"title": "Два файла"},
        cookies=user["cookies"],
    )
    assert response.status_code == 400
    after = {p.name for p in uploads.UPLOADS_DIR.iterdir() if p.is_file()}
    assert after == before


# --- B5: PATCH нормализует теги как создание ---


def test_b5_patch_normalizes_tags(client, user, monkeypatch):
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    pin = upload(user).json()["pin"]
    tags = ["#tag", "  # padded  ", "x" * 100000, *[f"t{i}" for i in range(10)]]
    response = client.patch(
        f"/api/pins/{pin['id']}", json={"tags": tags}, cookies=user["cookies"]
    )
    assert response.status_code == 200, response.text
    saved = response.json()["pin"]["tags"]
    assert saved == ["tag", "padded", "x" * 40, "t0", "t1", "t2", "t3", "t4"]


# --- B6: владелец видит свой скрытый опубликованный пин ---


def test_b6_owner_sees_hidden_published_pin(client, user, register):
    pin = upload(user).json()["pin"]
    with connection() as conn:
        conn.execute("update pins set is_hidden = 1 where id = ?", (pin["id"],))
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404
    own = client.get(f"/api/pin/{pin['id']}", cookies=user["cookies"])
    assert own.status_code == 200 and own.json()["id"] == pin["id"]
    stranger = register()
    assert client.get(f"/api/pin/{pin['id']}", cookies=stranger.cookies).status_code == 404


# --- B7: при выключенных джобах пин не остаётся в processing ---


def test_b7_disabled_jobs_process_pin_synchronously(client, user, monkeypatch):
    from backend import processing

    monkeypatch.setenv("PINLY_JOBS_DISABLED", "1")
    monkeypatch.setenv("PINLY_JOBS_INLINE", "0")
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    monkeypatch.setattr(processing.local_text_moderation, "enabled", lambda: False)

    created = upload(user, content=PNG)
    assert created.status_code == 200, created.text
    pin = created.json()["pin"]
    assert pin["status"] == "published"
    assert db("select status from pins where id = ?", (pin["id"],))[0]["status"] == "published"

    async def fake_read_page(_url):
        return {
            "title": "Со страницы",
            "description": "",
            "image_url": "https://upload.wikimedia.org/a.png",
            "canonical_url": "https://blog.test/jobs-page",
            "page_url": "https://blog.test/jobs-page",
            "width": 1200,
            "height": 1600,
            "license": "",
            "license_url": "",
            "fetch_status": "ok",
            "fetched_at": 1234567890.0,
            "phash": "abcdef0123456789",
        }

    monkeypatch.setattr(pagereader, "read_page", fake_read_page)
    monkeypatch.setattr(pins_router.local_text_moderation, "enabled", lambda: False)
    from_url = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/jobs-page"},
        cookies=user["cookies"],
    )
    assert from_url.status_code == 200, from_url.text
    assert from_url.json()["pin"]["status"] == "published"
    assert from_url.json()["duplicate"] is False


# --- B8: новый битый аватар не удаляет старый ---


def test_b8_broken_new_avatar_keeps_old_file(client, user):
    first = client.post(
        "/api/auth/avatar",
        files={"file": ("me.png", PNG, "image/png")},
        cookies=user["cookies"],
    )
    assert first.status_code == 200, first.text
    old_url = first.json()["user"]["avatarUrl"]
    old_name = uploads.basename(old_url)
    assert uploads.exists(old_name)

    broken = client.post(
        "/api/auth/avatar",
        files={"file": ("bad.jpg", b"\xff\xd8\xff" + b"bad", "image/jpeg")},
        cookies=user["cookies"],
    )
    assert broken.status_code == 400
    assert uploads.exists(old_name)
    assert client.get(old_url).status_code == 200
    me = client.get("/api/auth/me", cookies=user["cookies"]).json()["user"]
    assert me["avatarUrl"] == old_url


# --- B11: реакции и вкус не доверяют отозванному/забаненному JWT ---


def test_b11_reactions_and_taste_reject_revoked_token(client, register):
    account = register()
    cookies = {"pinly_session": account.cookies["pinly_session"]}
    user_id = account.json()["user"]["id"]
    pin = upload({"client": client, "cookies": cookies}).json()["pin"]
    client.put(f"/api/likes/{pin['id']}", cookies=cookies)
    client.put(f"/api/pin/{pin['id']}/reactions/inspired", cookies=cookies)

    assert client.post("/api/auth/logout", cookies=cookies).status_code == 200
    old = {"pinly_session": cookies["pinly_session"]}
    taste = client.get("/api/taste/pins", cookies=old).json()
    assert taste == {"userId": None, "likeIds": [], "saveIds": []}
    reactions = client.get(f"/api/pin/{pin['id']}/reactions", cookies=old).json()
    assert reactions["mine"] == []
    assert reactions["counts"]["inspired"] == 1
    assert user_id  # аккаунт существует, отозвана именно сессия


def test_b11_reactions_and_taste_reject_blocked_token(client, register):
    account = register()
    cookies = {"pinly_session": account.cookies["pinly_session"]}
    user_id = account.json()["user"]["id"]
    pin = upload({"client": client, "cookies": cookies}).json()["pin"]
    client.put(f"/api/pin/{pin['id']}/reactions/useful", cookies=cookies)
    with connection() as conn:
        conn.execute("update users set is_blocked = 1 where id = ?", (user_id,))

    assert client.get("/api/taste/pins", cookies=cookies).json() == {
        "userId": None,
        "likeIds": [],
        "saveIds": [],
    }
    reactions = client.get(f"/api/pin/{pin['id']}/reactions", cookies=cookies).json()
    assert reactions["mine"] == []


# --- L1: стандартный nopin meta name="pinterest" content="nopin" ---


def test_l1_standard_pinterest_nopin_is_recognized(monkeypatch):
    html = (
        '<html><head><meta name="pinterest" content="nopin">'
        '<meta property="og:image" content="https://example.test/a.png"></head></html>'
    )
    page = pagereader.parse_page_html(html, "https://blog.test/page")
    assert page["nopin"] is True
    # старый формат тоже по-прежнему распознаётся
    legacy = pagereader.parse_page_html(
        '<html><head><meta name="nopin" content="nopin"></head></html>',
        "https://blog.test/page",
    )
    assert legacy["nopin"] is True

    seen = []

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def fake_fetch(_client, url, max_bytes=0, **kwargs):
        seen.append(url)
        return html.encode("utf-8"), "text/html; charset=utf-8", url

    monkeypatch.setattr(fetching, "make_client", lambda: _FakeClient())
    monkeypatch.setattr(fetching, "fetch_capped_response", fake_fetch)
    with pytest.raises(HTTPException) as err:
        asyncio.run(pagereader.read_page("https://blog.test/page"))
    assert err.value.status_code == 422
    assert err.value.detail == "nopin"
    assert seen == ["https://blog.test/page"]


# --- L2: IPv6-адрес в pinning оборачивается в скобки ---


def test_l2_fetch_pins_ipv6_with_brackets(monkeypatch):
    seen = []

    class _Ok:
        status_code = 200
        headers = {"content-type": "image/png"}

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
        fetching,
        "resolve",
        lambda url: ("cdn.test", "2606:4700::6810:84e5", "https://cdn.test/a.png"),
    )
    content = asyncio.run(fetching.fetch_capped(_Client(), "https://cdn.test/a.png"))
    assert content == b"ok"
    url, kwargs = seen[0]
    assert url == "https://[2606:4700::6810:84e5]/a.png"
    assert kwargs["headers"]["Host"] == "cdn.test"
    assert kwargs["extensions"]["sni_hostname"] == "cdn.test"


# --- L3: картинка с любого публичного https-хоста сохраняется локально ---


def test_l3_read_page_accepts_non_allowlisted_image_host(monkeypatch):
    html = (
        '<html><head><meta property="og:title" content="Обычный сайт">'
        '<meta property="og:image" content="https://cdn.example.test/pic.png">'
        '<link rel="canonical" href="https://blog.test/page"></head></html>'
    )
    seen = []

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def fake_fetch(_client, url, max_bytes=0, **kwargs):
        seen.append(url)
        if url.endswith("/page"):
            return html.encode("utf-8"), "text/html; charset=utf-8", url
        assert kwargs.get("allowed_content_type") == ("image/",)
        return PNG, "image/png", url

    monkeypatch.setattr(fetching, "make_client", lambda: _FakeClient())
    monkeypatch.setattr(fetching, "fetch_capped_response", fake_fetch)
    page = asyncio.run(pagereader.read_page("https://blog.test/page"))
    assert page["image_url"] == "https://cdn.example.test/pic.png"
    assert page["image_bytes"] == PNG
    assert page["width"] >= 1 and page["height"] >= 1
    assert len(page["phash"]) == 16
    assert seen == ["https://blog.test/page", "https://cdn.example.test/pic.png"]


def test_l3_from_url_stores_local_file_and_deduplicates(client, user, monkeypatch):
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    meta = {
        "title": "Дом на обычном сайте",
        "description": "Описание",
        "image_url": "https://cdn.example.test/pic.png",
        "image_bytes": PNG,
        "canonical_url": "https://blog.test/local-page",
        "page_url": "https://blog.test/local-page",
        "width": 1200,
        "height": 1600,
        "license": "cc by 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "fetch_status": "ok",
        "fetched_at": 1234567890.0,
        "phash": "0123456789abcdef",
    }

    async def fake_read_page(_url):
        return dict(meta)

    monkeypatch.setattr(pins_router.pagereader, "read_page", fake_read_page)
    monkeypatch.setattr(pins_router.local_text_moderation, "enabled", lambda: False)

    first = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/local-page"},
        cookies=user["cookies"],
    )
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["duplicate"] is False
    pin = data["pin"]
    assert pin["sourceUrl"].startswith("/api/uploads/")
    assert pin["pageUrl"] == "https://blog.test/local-page"
    assert pin["license"] == "cc by 4.0"
    assert pin["status"] == "published"
    stored = uploads.basename(pin["sourceUrl"])
    assert uploads.exists(stored)
    assert db("select source_url from pins where id = ?", (pin["id"],))[0]["source_url"] == ""

    before = {p.name for p in uploads.UPLOADS_DIR.iterdir() if p.is_file()}
    second = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/local-page"},
        cookies=user["cookies"],
    )
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["pin"]["id"] == pin["id"]
    after = {p.name for p in uploads.UPLOADS_DIR.iterdir() if p.is_file()}
    assert after == before
