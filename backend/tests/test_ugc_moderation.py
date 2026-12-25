# -*- coding: utf-8 -*-
"""Модерация пользовательских текстов (backend/ugc_moderation): комментарии,
названия/описания досок и групп, сообщения чатов.

Модель подменяется monkeypatch'ем: тесты проверяют политику helper'а
(422 на отказ, fail-open на сбой, пропуск при выключенной модерации), а не
качество классификаторов — оно покрыто test_text_moderation.py.
"""

import pytest

from conftest import PNG, upload
from backend import ugc_moderation


def _enable(monkeypatch, assess):
    monkeypatch.setattr(ugc_moderation.local_text_moderation, "enabled", lambda: True)
    monkeypatch.setattr(ugc_moderation.local_text_moderation, "assess", assess)


def _reject(monkeypatch):
    assessment = {
        "verdict": "rejected",
        "skipped": False,
        "summary": "спам или реклама (95%)",
        "violations": [{"type": "spam", "score": 0.95}],
    }
    _enable(monkeypatch, lambda *a, **k: dict(assessment))


def _pass(monkeypatch):
    _enable(monkeypatch, lambda *a, **k: {"verdict": "pass", "skipped": False, "summary": ""})


def _boom(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("модель упала")

    _enable(monkeypatch, broken)


def _disable(monkeypatch):
    monkeypatch.setattr(ugc_moderation.local_text_moderation, "enabled", lambda: False)

    def must_not_run(*a, **k):
        raise AssertionError("assess не должен вызываться при выключенной модерации")

    monkeypatch.setattr(ugc_moderation.local_text_moderation, "assess", must_not_run)


def _chat(client, user, register):
    other = register()
    response = client.post(
        "/api/chats", json={"userId": other.json()["user"]["id"]}, cookies=user["cookies"]
    )
    assert response.status_code == 200, response.text
    return response.json()["chat"]["id"]


# --- helper -------------------------------------------------------------


def test_check_text_skips_blank_without_inference(monkeypatch):
    def must_not_run(*a, **k):
        raise AssertionError("пустой текст не должен уходить в инференс")

    _enable(monkeypatch, must_not_run)
    assert ugc_moderation.check_text("") is None
    assert ugc_moderation.check_text("   ") is None
    assert ugc_moderation.check_text(None) is None


def test_check_text_passes_urls_to_assess(monkeypatch):
    calls = []

    def capture(text, urls=None):
        calls.append((text, urls))
        return {"verdict": "pass", "summary": ""}

    _enable(monkeypatch, capture)
    ugc_moderation.check_text("Текст со ссылкой", ["https://example.test"])
    assert calls == [("Текст со ссылкой", ["https://example.test"])]


# --- 422 на отказ модели ------------------------------------------------


def test_comment_rejected_with_422(client, user, monkeypatch):
    pin = upload(user, content=PNG).json()["pin"]
    _reject(monkeypatch)
    response = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Текст комментария"},
        cookies=user["cookies"],
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Комментарий отклонён: спам или реклама (95%)"


def test_board_create_and_rename_rejected_with_422(client, user, monkeypatch):
    _reject(monkeypatch)
    created = client.post(
        "/api/boards", json={"title": "Название доски"}, cookies=user["cookies"]
    )
    assert created.status_code == 422
    assert created.json()["detail"].startswith("Текст отклонён:")

    _pass(monkeypatch)
    board = client.post(
        "/api/boards", json={"title": "Чистая доска"}, cookies=user["cookies"]
    )
    assert board.status_code == 200, board.text
    board_id = board.json()["board"]["id"]

    _reject(monkeypatch)
    renamed = client.patch(
        f"/api/boards/{board_id}",
        json={"title": "Новое название"},
        cookies=user["cookies"],
    )
    assert renamed.status_code == 422
    assert renamed.json()["detail"].startswith("Текст отклонён:")


def test_group_create_title_and_description_rejected_with_422(client, user, monkeypatch):
    _reject(monkeypatch)
    bad_title = client.post(
        "/api/groups",
        json={"title": "Название группы", "description": "Чистое описание"},
        cookies=user["cookies"],
    )
    assert bad_title.status_code == 422
    assert bad_title.json()["detail"].startswith("Текст отклонён:")

    bad_desc = client.post(
        "/api/groups",
        json={"title": "Чистое название", "description": "Описание группы"},
        cookies=user["cookies"],
    )
    assert bad_desc.status_code == 422
    assert bad_desc.json()["detail"].startswith("Текст отклонён:")


def test_group_update_title_and_description_rejected_with_422(client, user, monkeypatch):
    _pass(monkeypatch)
    created = client.post(
        "/api/groups",
        json={"title": "Чистое название", "description": "Чистое описание"},
        cookies=user["cookies"],
    )
    assert created.status_code == 200, created.text
    group_id = created.json()["group"]["id"]

    _reject(monkeypatch)
    bad_title = client.patch(
        f"/api/groups/{group_id}",
        json={"title": "Новое название", "description": "Чистое описание"},
        cookies=user["cookies"],
    )
    assert bad_title.status_code == 422
    assert bad_title.json()["detail"].startswith("Текст отклонён:")

    bad_desc = client.patch(
        f"/api/groups/{group_id}",
        json={"title": "Новое название", "description": "Новое описание"},
        cookies=user["cookies"],
    )
    assert bad_desc.status_code == 422
    assert bad_desc.json()["detail"].startswith("Текст отклонён:")


def test_chat_message_rejected_with_422(client, user, register, monkeypatch):
    chat_id = _chat(client, user, register)
    pin = upload(user, content=PNG).json()["pin"]
    _reject(monkeypatch)
    bad = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "Текст сообщения"},
        cookies=user["cookies"],
    )
    assert bad.status_code == 422
    assert bad.json()["detail"].startswith("Текст отклонён:")

    # сообщение-карточка без текста проходит: пустой текст не модерируется
    card = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "pin", "pinId": pin["id"], "pinData": pin},
        cookies=user["cookies"],
    )
    assert card.status_code == 200, card.text


# --- pass / fail-open / disabled ---------------------------------------


def test_clean_text_passes_all_four_endpoints(client, user, register, monkeypatch):
    chat_id = _chat(client, user, register)
    _pass(monkeypatch)

    pin = upload(user, content=PNG).json()["pin"]
    comment = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Красивый интерьер"},
        cookies=user["cookies"],
    )
    assert comment.status_code == 200, comment.text

    board = client.post(
        "/api/boards", json={"title": "Идеи для дома"}, cookies=user["cookies"]
    )
    assert board.status_code == 200, board.text
    board_id = board.json()["board"]["id"]
    rename = client.patch(
        f"/api/boards/{board_id}", json={"title": "Новое имя"}, cookies=user["cookies"]
    )
    assert rename.status_code == 200, rename.text

    group = client.post(
        "/api/groups",
        json={"title": "Рецепты", "description": "Вкусные блюда"},
        cookies=user["cookies"],
    )
    assert group.status_code == 200, group.text
    group_id = group.json()["group"]["id"]
    update = client.patch(
        f"/api/groups/{group_id}",
        json={"title": "Рецепты и идеи", "description": "Про еду"},
        cookies=user["cookies"],
    )
    assert update.status_code == 200, update.text

    message = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "Привет!"},
        cookies=user["cookies"],
    )
    assert message.status_code == 200, message.text


def test_inference_error_is_fail_open(client, user, register, monkeypatch):
    chat_id = _chat(client, user, register)
    pin = upload(user, content=PNG).json()["pin"]
    _boom(monkeypatch)

    comment = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Комментарий"},
        cookies=user["cookies"],
    )
    assert comment.status_code == 200, comment.text

    board = client.post(
        "/api/boards", json={"title": "Доска"}, cookies=user["cookies"]
    )
    assert board.status_code == 200, board.text
    board_id = board.json()["board"]["id"]
    rename = client.patch(
        f"/api/boards/{board_id}", json={"title": "Новое имя"}, cookies=user["cookies"]
    )
    assert rename.status_code == 200, rename.text

    group = client.post(
        "/api/groups",
        json={"title": "Группа", "description": "Описание"},
        cookies=user["cookies"],
    )
    assert group.status_code == 200, group.text
    group_id = group.json()["group"]["id"]
    update = client.patch(
        f"/api/groups/{group_id}",
        json={"title": "Новая группа", "description": "Новое описание"},
        cookies=user["cookies"],
    )
    assert update.status_code == 200, update.text

    message = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "Привет!"},
        cookies=user["cookies"],
    )
    assert message.status_code == 200, message.text


def test_disabled_moderation_skips_all_four_endpoints(client, user, register, monkeypatch):
    chat_id = _chat(client, user, register)
    pin = upload(user, content=PNG).json()["pin"]
    _disable(monkeypatch)

    comment = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Комментарий"},
        cookies=user["cookies"],
    )
    assert comment.status_code == 200, comment.text

    board = client.post(
        "/api/boards", json={"title": "Доска"}, cookies=user["cookies"]
    )
    assert board.status_code == 200, board.text
    board_id = board.json()["board"]["id"]
    rename = client.patch(
        f"/api/boards/{board_id}", json={"title": "Новое имя"}, cookies=user["cookies"]
    )
    assert rename.status_code == 200, rename.text

    group = client.post(
        "/api/groups",
        json={"title": "Группа", "description": "Описание"},
        cookies=user["cookies"],
    )
    assert group.status_code == 200, group.text
    group_id = group.json()["group"]["id"]
    update = client.patch(
        f"/api/groups/{group_id}",
        json={"title": "Новая группа", "description": "Новое описание"},
        cookies=user["cookies"],
    )
    assert update.status_code == 200, update.text

    message = client.post(
        f"/api/chats/{chat_id}/messages",
        json={"kind": "text", "text": "Привет!"},
        cookies=user["cookies"],
    )
    assert message.status_code == 200, message.text
