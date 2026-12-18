# «Сохранить по ссылке»: серверное извлечение метаданных, дедупликация,
# атрибуция и обратная совместимость со старым source_url картинки.

from fastapi import HTTPException

from backend import pagereader
from backend.routers import pins as pins_router


PAGE_META = {
    "title": "Дом у моря",
    "description": "Светлый интерьер с террасой",
    "image_url": "https://upload.wikimedia.org/a.png",
    "canonical_url": "https://blog.test/posts/1",
    "page_url": "https://blog.test/posts/1",
    "width": 1200,
    "height": 1600,
    "license": "cc by 4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "fetch_status": "ok",
    "fetched_at": 1234567890.0,
    "phash": "0123456789abcdef",
}


def _page(monkeypatch, meta=None, *, error=None):
    async def fake_read_page(_url):
        if error is not None:
            raise error
        return dict(meta or PAGE_META)

    monkeypatch.setattr(pagereader, "read_page", fake_read_page)
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    monkeypatch.setattr(pins_router.local_text_moderation, "enabled", lambda: False)


def test_from_url_page_extracts_metadata_and_attribution(client, user, monkeypatch):
    _page(monkeypatch)
    response = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/posts/1", "category": "Интерьер"},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["duplicate"] is False
    pin = data["pin"]
    assert pin["title"] == "Дом у моря"
    assert pin["description"] == "Светлый интерьер с террасой"
    assert pin["width"] == 1200 and pin["height"] == 1600
    assert pin["sourceUrl"] == "https://upload.wikimedia.org/a.png"
    assert pin["pageUrl"] == "https://blog.test/posts/1"
    assert pin["provider"] == "blog.test"
    assert pin["license"] == "cc by 4.0"
    assert pin["licenseUrl"] == "https://creativecommons.org/licenses/by/4.0/"
    assert pin["status"] == "published"

    # публичная страница пина отдаёт ту же атрибуцию
    public = client.get(f"/api/pin/{pin['id']}")
    assert public.status_code == 200
    assert public.json()["pageUrl"] == "https://blog.test/posts/1"
    assert public.json()["license"] == "cc by 4.0"


def test_from_url_deduplicates_same_page_and_same_phash(client, user, monkeypatch):
    _page(monkeypatch)
    first = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/posts/1"},
        cookies=user["cookies"],
    )
    assert first.status_code == 200
    first_id = first.json()["pin"]["id"]

    # тот же канонический адрес — возвращается существующий пин, копия не плодится
    second = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/posts/1"},
        cookies=user["cookies"],
    )
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["pin"]["id"] == first_id

    # другой URL, но тот же pHash у того же автора — тоже дубль
    other = dict(PAGE_META, canonical_url="https://blog.test/posts/2", page_url="https://blog.test/posts/2")
    _page(monkeypatch, other)
    third = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/posts/2"},
        cookies=user["cookies"],
    )
    assert third.status_code == 200
    assert third.json()["duplicate"] is True
    assert third.json()["pin"]["id"] == first_id


def test_from_url_nopin_and_moderation_reject_before_insert(client, user, monkeypatch):
    _page(monkeypatch, error=HTTPException(422, "nopin"))
    rejected = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/nopin"},
        cookies=user["cookies"],
    )
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "nopin"

    _page(monkeypatch)
    monkeypatch.setattr(pins_router.local_text_moderation, "enabled", lambda: True)
    monkeypatch.setattr(
        pins_router.local_text_moderation,
        "assess",
        lambda _text, _urls=None: {"verdict": "rejected", "summary": "оскорбление"},
    )
    blocked = client.post(
        "/api/pins/from-url",
        json={"page_url": "https://blog.test/posts/1"},
        cookies=user["cookies"],
    )
    assert blocked.status_code == 422
    assert "отклонён" in blocked.json()["detail"]


def test_from_url_legacy_source_url_still_works(client, user, monkeypatch):
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    response = client.post(
        "/api/pins/from-url",
        json={
            "source_url": "https://upload.wikimedia.org/a.png",
            "title": "Старый клиент",
            "description": "Описание",
            "category": "Интерьер",
            "width": 800,
            "height": 1200,
        },
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["duplicate"] is False
    pin = data["pin"]
    assert pin["title"] == "Старый клиент"
    assert pin["sourceUrl"] == "https://upload.wikimedia.org/a.png"
    assert pin["width"] == 800 and pin["height"] == 1200
    # без page_url атрибуции страницы нет
    assert "pageUrl" not in pin
    assert "license" not in pin


def test_from_url_rejects_bad_legacy_input(client, user, monkeypatch):
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    for body in (
        {"source_url": "http://upload.wikimedia.org/a.png"},
        {"source_url": "https://evil-flickr.com/a.png"},
        {},
    ):
        response = client.post("/api/pins/from-url", json=body, cookies=user["cookies"])
        assert response.status_code == 400, (body, response.status_code, response.text)
