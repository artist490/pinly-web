# Сборка доски по теме (A4): доска создаётся (if_missing), пины — предпросмотр
# из семантического поиска, клиент сохраняет их существующим PUT.

import pytest

from backend import pins as pins_module

from conftest import PNG, upload


@pytest.fixture
def embeddings_stub(monkeypatch):
    monkeypatch.setenv("EMBED_API_KEY", "test-key")

    async def fake_embed(texts):
        return [[1.0, 0.0]]

    monkeypatch.setattr(pins_module, "embed_texts", fake_embed)
    return fake_embed


def test_ai_board_creates_board_and_suggests(client, user, embeddings_stub, monkeypatch):
    card = upload(user, content=PNG, title="Тёплый свет").json()["pin"]
    pin_id = card["id"]

    async def fake_search(q, limit=12, exclude_ids=None):
        return [card]

    monkeypatch.setattr(pins_module, "semantic_search", fake_search)
    res = client.post(
        "/api/boards/ai",
        json={"title": "Спальня мечты", "prompt": "уютная спальня с тёплым светом"},
        cookies=user["cookies"],
    )
    assert res.status_code == 200
    data = res.json()
    assert data["board"]["title"] == "Спальня мечты"
    assert [p["id"] for p in data["pins"]] == [pin_id]

    # повторный вызов не плодит копии доски (if_missing)
    res2 = client.post(
        "/api/boards/ai",
        json={"title": "Спальня мечты", "prompt": "другое"},
        cookies=user["cookies"],
    )
    assert res2.json()["board"]["id"] == data["board"]["id"]


def test_ai_board_without_embeddings_empty_suggests(client, user, monkeypatch):
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    res = client.post(
        "/api/boards/ai",
        json={"title": "Дача", "prompt": "что-то для дачи"},
        cookies=user["cookies"],
    )
    assert res.status_code == 200
    assert res.json()["pins"] == []


def test_ai_board_requires_session(client):
    assert (
        client.post("/api/boards/ai", json={"title": "x", "prompt": "y"}).status_code == 401
    )
