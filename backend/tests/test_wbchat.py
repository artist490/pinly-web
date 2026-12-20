# WB Chat-бот: привязка аккаунта, доставка уведомлений и админ-кнопки.
#
# Сеть не трогается: HTTP-вызовы Bot API подменяются записывающей заглушкой,
# а обновления (getUpdates) подаются прямо в wbbot.handle_update — тот же
# код, что крутит long polling в проде. Проверяем гарантии продукта:
#  * код привязки одноразовый и живёт ограниченное время;
#  * уведомление уходит только привязанному чату и уважает настройки;
#  * админ-команды и кнопки — только владельцу, вердикт пишется в аудит;
#  * токен бота не попадает в текст ошибки;
#  * привязка видна в выгрузке и стирается вместе с аккаунтом.

import asyncio
import logging
import uuid

import httpx
import pytest

from backend import erasure, jobs, mail, wbchat, wbchat_api, wbbot
from backend.db import connection

from conftest import upload


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("PINLY_WBCHAT_ENABLED", "1")
    monkeypatch.setenv("PINLY_WBCHAT_BOT_TOKEN", "test-token")
    monkeypatch.setenv("PINLY_WBCHAT_BOT_NAME", "@pinly_test")
    monkeypatch.setenv("PINLY_PUBLIC_URL", "https://pinly.test")
    monkeypatch.delenv("PINLY_WBCHAT_API_BASE", raising=False)


@pytest.fixture
def sent(monkeypatch):
    """Записывающая заглушка Bot API: сообщения, правки карточек, ответы на
    нажатия. Ни один тест этого файла не ходит в сеть."""
    messages: list[dict] = []
    edits: list[dict] = []
    answers: list[dict] = []

    async def send_message(chat_id, text, reply_markup=None, **_kwargs):
        messages.append({"chatId": int(chat_id), "text": text, "markup": reply_markup})

    async def edit_message_text(chat_id, message_id, text, reply_markup=None):
        edits.append(
            {
                "chatId": int(chat_id),
                "messageId": int(message_id),
                "text": text,
                "markup": reply_markup,
            }
        )

    async def answer_callback_query(callback_query_id, text=None, show_alert=False):
        answers.append(
            {"id": str(callback_query_id), "text": text, "alert": bool(show_alert)}
        )

    monkeypatch.setattr(wbchat_api, "send_message", send_message)
    monkeypatch.setattr(wbchat_api, "edit_message_text", edit_message_text)
    monkeypatch.setattr(wbchat_api, "answer_callback_query", answer_callback_query)
    return {"messages": messages, "edits": edits, "answers": answers}


def _chat_id() -> int:
    # разные тесты делят одну тестовую базу — чат не должен совпасть
    return uuid.uuid4().int % 900_000_000 + 1_000


def _message(chat_id: int, text: str) -> dict:
    return {
        "update_id": uuid.uuid4().int % 1_000_000_000,
        "message": {
            "message_id": 1,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id},
            "text": text,
        },
    }


def _callback(chat_id: int, data: str, message_id: int = 10) -> dict:
    return {
        "update_id": uuid.uuid4().int % 1_000_000_000,
        "callback_query": {
            "id": str(uuid.uuid4()),
            "from": {"id": chat_id},
            "message": {
                "message_id": message_id,
                "chat": {"id": chat_id, "type": "private"},
                "text": "Карточка",
            },
            "data": data,
        },
    }


def _link(client, user, chat_id: int) -> str:
    """Получить код через API и погасить его сообщением /start, как человек."""
    response = client.post("/api/wbchat/link-code", cookies=user["cookies"])
    assert response.status_code == 200, response.text
    code = response.json()["code"]
    asyncio.run(wbbot.handle_update(_message(chat_id, f"/start {code}")))
    return code


def _report_status(report_id: str) -> str:
    with connection() as conn:
        return conn.execute(
            "select status from reports where id = ?", (report_id,)
        ).fetchone()["status"]


def test_status_and_link_code_gate_without_token(client, user, monkeypatch):
    monkeypatch.delenv("PINLY_WBCHAT_ENABLED", raising=False)
    monkeypatch.delenv("PINLY_WBCHAT_BOT_TOKEN", raising=False)
    status = client.get("/api/wbchat/status", cookies=user["cookies"]).json()
    assert status == {"enabled": False, "linked": False, "linkedAt": None, "botName": ""}
    # выключенный канал не выдаёт кодов, но отвязать уже привязанный чат можно
    assert client.post("/api/wbchat/link-code", cookies=user["cookies"]).status_code == 404
    assert client.delete("/api/wbchat/link", cookies=user["cookies"]).status_code == 204


def test_link_code_is_one_time_and_links_chat(client, user, enabled, sent):
    chat_id = _chat_id()
    code = client.post("/api/wbchat/link-code", cookies=user["cookies"]).json()["code"]
    assert len(code) == wbchat.LINK_CODE_LEN
    assert wbchat.status(user["id"])["linked"] is False
    with connection() as conn:
        stored = conn.execute(
            "select code from wbchat_link_codes where user_id = ?", (user["id"],)
        ).fetchone()["code"]
    # в базе HMAC-хэш, а не код: утечка таблицы не даёт готовых привязок
    assert stored != code and len(stored) == 64

    asyncio.run(wbbot.handle_update(_message(chat_id, f"/start {code}")))
    assert wbchat.status(user["id"])["linked"] is True
    assert wbchat.linked_chat(user["id"]) == chat_id
    assert wbchat.user_of_chat(chat_id)["id"] == user["id"]
    assert any("Готово" in item["text"] for item in sent["messages"])

    # повторное использование кода другим чатом ничего не привязывает
    second_chat = _chat_id()
    asyncio.run(wbbot.handle_update(_message(second_chat, f"/start {code}")))
    assert wbchat.user_of_chat(second_chat) is None
    assert any("Код не подошёл" in item["text"] for item in sent["messages"])


def test_new_code_replaces_previous(client, user, enabled, sent):
    first = client.post("/api/wbchat/link-code", cookies=user["cookies"]).json()["code"]
    second = client.post("/api/wbchat/link-code", cookies=user["cookies"]).json()["code"]
    assert first != second
    chat_id = _chat_id()
    asyncio.run(wbbot.handle_update(_message(chat_id, f"/start {first}")))
    # старый код погашен новым ещё до использования
    assert wbchat.user_of_chat(chat_id) is None


def test_unlink_and_status_are_per_account(client, user, register, enabled, sent):
    chat_id = _chat_id()
    _link(client, user, chat_id)
    other = register(display_name="Сосед")

    assert client.get("/api/wbchat/status", cookies=user["cookies"]).json()["linked"] is True
    assert client.get("/api/wbchat/status", cookies=other.cookies).json()["linked"] is False

    assert client.delete("/api/wbchat/link", cookies=user["cookies"]).status_code == 204
    assert wbchat.status(user["id"])["linked"] is False
    assert wbchat.linked_chat(user["id"]) is None
    assert wbchat.user_of_chat(chat_id) is None


def test_like_delivery_uses_same_text_and_pin_link(client, user, register, enabled, sent):
    chat_id = _chat_id()
    _link(client, user, chat_id)
    actor = register(display_name="Аня")
    pin = upload(user, title="Спокойная спальня").json()["pin"]

    client.put(f"/api/likes/{pin['id']}", cookies=actor.cookies)

    delivered = [
        item
        for item in sent["messages"]
        if item["chatId"] == chat_id and "Аня" in item["text"]
    ]
    assert delivered, sent["messages"]
    text = delivered[-1]["text"]
    assert "Спокойная спальня" in text
    assert f"https://pinly.test/pin/{pin['id']}" in text


def test_disabled_notification_type_is_not_delivered(client, user, register, enabled, sent):
    chat_id = _chat_id()
    _link(client, user, chat_id)
    client.put(
        "/api/notifications/prefs", json={"prefs": {"like": False}}, cookies=user["cookies"]
    )
    actor = register(display_name="Без лайков")
    pin = upload(user, title="Тихий пин").json()["pin"]

    client.put(f"/api/likes/{pin['id']}", cookies=actor.cookies)

    assert not any(
        item["chatId"] == chat_id and "нравится ваш пин" in item["text"]
        for item in sent["messages"]
    )


def test_export_and_erasure_include_wbchat_link(client, user, enabled, sent):
    chat_id = _chat_id()
    _link(client, user, chat_id)

    data = client.get("/api/auth/export", cookies=user["cookies"]).json()
    assert data["wbchat"]["linked"] is True
    assert data["wbchat"]["chatId"] == chat_id

    with connection() as conn:
        row = conn.execute("select * from users where id = ?", (user["id"],)).fetchone()
    erasure.erase_account(row)
    assert wbchat.status(user["id"])["linked"] is False
    with connection() as conn:
        links = conn.execute(
            "select count(*) as c from wbchat_links where user_id = ?", (user["id"],)
        ).fetchone()["c"]
        codes = conn.execute(
            "select count(*) as c from wbchat_link_codes where user_id = ?", (user["id"],)
        ).fetchone()["c"]
    assert links == 0 and codes == 0


def _owner_setup(client, register, monkeypatch, sent):
    email = f"owner-{uuid.uuid4().hex[:8]}@example.test"
    monkeypatch.setenv("PINLY_OWNER_EMAIL", email)
    response = register(email=email, display_name="Владелец")
    owner = {
        "client": client,
        "id": response.json()["user"]["id"],
        "cookies": response.cookies,
    }
    chat_id = _chat_id()
    _link(client, owner, chat_id)
    return owner, chat_id


def test_admin_reports_require_owner_and_record_audit(
    client, user, register, enabled, sent, monkeypatch
):
    owner, owner_chat = _owner_setup(client, register, monkeypatch, sent)
    reporter = register(display_name="Жалобщик")

    created = client.post(
        "/api/reports",
        json={"target_type": "pin", "target_id": "ov-admin-test", "reason": "spam"},
        cookies=reporter.cookies,
    )
    assert created.status_code == 200
    report_id = created.json()["id"]
    # новый отчёт — сразу пинг владельцу в привязанный чат
    assert any(
        item["chatId"] == owner_chat and "Новая жалоба" in item["text"]
        for item in sent["messages"]
    )

    # не-владелец, привязавший свой чат, кнопкой ничего не решает
    stranger_chat = _chat_id()
    _link(client, user, stranger_chat)
    asyncio.run(wbbot.handle_update(_callback(stranger_chat, f"adm:r:{report_id}:dismiss")))
    assert any(item["text"] == "Нет доступа" for item in sent["answers"])
    assert _report_status(report_id) == "open"

    # владелец видит очередь и решает жалобу кнопкой «Отклонить»
    asyncio.run(wbbot.handle_update(_message(owner_chat, "/reports")))
    data = None
    for item in sent["messages"]:
        for row in ((item.get("markup") or {}).get("inline_keyboard") or []):
            for button in row:
                if button.get("callback_data") == f"adm:r:{report_id}:dismiss":
                    data = button["callback_data"]
    assert data is not None, sent["messages"]

    asyncio.run(wbbot.handle_update(_callback(owner_chat, data)))
    assert _report_status(report_id) == "resolved"
    assert any(item["text"] == "Жалоба отклонена" for item in sent["answers"])
    with connection() as conn:
        audit = conn.execute(
            "select action from admin_audit where target_id = ? order by id desc limit 1",
            (report_id,),
        ).fetchone()
    assert audit["action"] == "report_dismiss"


def test_admin_appeal_restore_from_chat(
    client, user, register, enabled, sent, monkeypatch
):
    owner, owner_chat = _owner_setup(client, register, monkeypatch, sent)
    author = register(display_name="Автор")
    pin = upload(
        {"client": client, "cookies": author.cookies}, title="Спорный пин"
    ).json()["pin"]
    # пина достаточно перевести в отклонённый: апелляция — право автора
    with connection() as conn:
        conn.execute(
            "update pins set status = 'rejected', is_hidden = 1 where id = ?", (pin["id"],)
        )
    appeal = client.post(
        "/api/appeals",
        json={"pin_id": pin["id"], "text": "Прошу пересмотреть"},
        cookies=author.cookies,
    )
    assert appeal.status_code == 200, appeal.text
    appeal_id = appeal.json()["id"]
    assert any(
        item["chatId"] == owner_chat and "Новая апелляция" in item["text"]
        for item in sent["messages"]
    )

    asyncio.run(wbbot.handle_update(_message(owner_chat, "/appeals")))
    data = None
    for item in sent["messages"]:
        for row in ((item.get("markup") or {}).get("inline_keyboard") or []):
            for button in row:
                if button.get("callback_data") == f"adm:a:{appeal_id}:restore":
                    data = button["callback_data"]
    assert data is not None, sent["messages"]

    asyncio.run(wbbot.handle_update(_callback(owner_chat, data)))
    with connection() as conn:
        row = conn.execute(
            "select status, is_hidden from pins where id = ?", (pin["id"],)
        ).fetchone()
        appeal_row = conn.execute(
            "select status from appeals where id = ?", (appeal_id,)
        ).fetchone()
    assert row["status"] == "published" and row["is_hidden"] == 0
    assert appeal_row["status"] == "restored"
    assert any(item["text"] == "Пин восстановлен" for item in sent["answers"])
    assert wbchat.user_of_chat(owner_chat)["id"] == owner["id"]


def test_profile_and_notification_toggles_from_chat(client, user, enabled, sent):
    chat_id = _chat_id()
    _link(client, user, chat_id)

    asyncio.run(wbbot.handle_update(_message(chat_id, "/profile")))
    assert any(
        "Pinly · профиль" in item["text"] and f"/profile/{user['id']}" in item["text"]
        for item in sent["messages"]
    )

    asyncio.run(wbbot.handle_update(_message(chat_id, "/notifications")))
    payload = next(item for item in reversed(sent["messages"]) if item["markup"])
    buttons = [b for row in payload["markup"]["inline_keyboard"] for b in row]
    like = next(b for b in buttons if b["callback_data"] == "nt:like")
    assert like["text"].startswith("✓")

    asyncio.run(wbbot.handle_update(_callback(chat_id, "nt:like")))
    from backend import notifications as notifications_mod

    assert notifications_mod.prefs_of(user["id"])["like"] is False
    assert any(item["text"] == "Выключено" for item in sent["answers"])
    assert sent["edits"] and "Лайки" in sent["edits"][-1]["text"]

    asyncio.run(wbbot.handle_update(_callback(chat_id, "nt:like")))
    assert notifications_mod.prefs_of(user["id"])["like"] is True


def test_admin_users_ban_and_pin_hide_from_chat(
    client, user, register, enabled, sent, monkeypatch
):
    owner, owner_chat = _owner_setup(client, register, monkeypatch, sent)
    target = register(display_name="Нарушитель")
    target_email = target.json()["user"]["email"]
    target_id = target.json()["user"]["id"]
    pin = upload(
        {"client": client, "cookies": target.cookies}, title="Сомнительный пин"
    ).json()["pin"]

    asyncio.run(wbbot.handle_update(_message(owner_chat, "/users Нарушитель")))
    assert any(
        "Нарушитель" in item["text"] and target_email in item["text"]
        for item in sent["messages"]
    )

    asyncio.run(wbbot.handle_update(_message(owner_chat, f"/user {target_email}")))
    card = next(item for item in reversed(sent["messages"]) if item["markup"])
    data = [
        b["callback_data"]
        for row in card["markup"]["inline_keyboard"]
        for b in row
    ]
    assert f"adm:u:{target_id}:ask_ban" in data

    sent["edits"].clear()
    asyncio.run(
        wbbot.handle_update(_callback(owner_chat, f"adm:u:{target_id}:ask_ban"))
    )
    confirm = next(item for item in reversed(sent["edits"]) if item["markup"])
    confirm_data = [
        b["callback_data"]
        for row in confirm["markup"]["inline_keyboard"]
        for b in row
    ]
    assert f"adm:u:{target_id}:ban" in confirm_data
    with connection() as conn:
        row = conn.execute(
            "select is_blocked from users where id = ?", (target_id,)
        ).fetchone()
    assert row["is_blocked"] == 0, "первый тап только спрашивает подтверждение"

    asyncio.run(wbbot.handle_update(_callback(owner_chat, f"adm:u:{target_id}:ban")))
    with connection() as conn:
        row = conn.execute(
            "select is_blocked from users where id = ?", (target_id,)
        ).fetchone()
        audit = conn.execute(
            "select action from admin_audit where target_id = ? order by id desc limit 1",
            (target_id,),
        ).fetchone()
    assert row["is_blocked"] == 1
    assert audit["action"] == "user.block"
    assert any(item["text"] == "Пользователь забанен" for item in sent["answers"])

    asyncio.run(wbbot.handle_update(_message(owner_chat, f"/pin {pin['id']}")))
    pin_card = next(item for item in reversed(sent["messages"]) if item["markup"])
    pin_data = [
        b["callback_data"]
        for row in pin_card["markup"]["inline_keyboard"]
        for b in row
    ]
    assert f"adm:p:{pin['id']}:hide" in pin_data

    asyncio.run(wbbot.handle_update(_callback(owner_chat, f"adm:p:{pin['id']}:hide")))
    with connection() as conn:
        hidden = conn.execute(
            "select is_hidden from pins where id = ?", (pin["id"],)
        ).fetchone()["is_hidden"]
    assert hidden == 1
    assert any(item["text"] == "Пин скрыт" for item in sent["answers"])

    asyncio.run(wbbot.handle_update(_message(owner_chat, "/audit")))
    assert any("user.block" in item["text"] for item in sent["messages"])
    assert owner["id"]


def test_api_error_never_contains_token(monkeypatch):
    monkeypatch.setenv("PINLY_WBCHAT_BOT_TOKEN", "SECRET-TOKEN")
    monkeypatch.setenv("PINLY_WBCHAT_API_BASE", "https://wb.example/api")

    class Boom:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url, json=None):
            # httpx добавляет URL в текст ошибки — клиент обязан его вычистить
            raise httpx.ConnectError(f"cannot connect to {url}")

    monkeypatch.setattr(wbchat_api.httpx, "AsyncClient", lambda **kwargs: Boom())
    with pytest.raises(wbchat_api.WbChatError) as err:
        asyncio.run(wbchat_api.call("getMe"))
    assert "SECRET-TOKEN" not in str(err.value)
    assert err.value.code == "network"


def test_httpx_log_never_contains_token(caplog):
    """Токен в пути URL: даже чужая строка лога httpx не должна его светить.
    httpx передаёт URL объектом httpx.URL, а не строкой — фильтр обязан
    чистить и такой аргумент."""
    caplog.set_level(logging.WARNING, logger="httpx")
    logging.getLogger("httpx").warning(
        "HTTP Request: POST %s", "https://wb.example/api/botSECRET-TOKEN/getUpdates"
    )
    logging.getLogger("httpx").warning(
        "HTTP Request: POST %s",
        httpx.URL("https://wb.example/api/botSECRET-TOKEN/getUpdates"),
    )
    assert "SECRET-TOKEN" not in caplog.text
    assert caplog.text.count("bot<token>") >= 2


def test_enqueue_sync_writes_job_without_loop(monkeypatch):
    """Sync-маршрут не может await: задача должна попасть в очередь строкой."""
    monkeypatch.delenv("PINLY_JOBS_INLINE", raising=False)
    monkeypatch.delenv("PINLY_JOBS_DISABLED", raising=False)
    job_id = jobs.enqueue_sync("wbchat_notify", {"userId": "no-such-user"})
    assert job_id
    try:
        with connection() as conn:
            row = conn.execute(
                "select kind, status from jobs where id = ?", (job_id,)
            ).fetchone()
        assert row["kind"] == "wbchat_notify"
        assert row["status"] == "queued"
    finally:
        with connection() as conn:
            conn.execute("delete from jobs where id = ?", (job_id,))


def test_wbchat_verification_flow_activates_account(client, enabled, sent, monkeypatch):
    """Регистрация при включённом WB-боте: без подтверждения сессии нет даже
    при выключенном почтовом коде; старт даёт код, бот подтверждает адрес,
    claim выдаёт сессию, код одноразовый и уже подтверждённый вход свободен."""
    monkeypatch.setenv("PINLY_EMAIL_VERIFICATION", "0")
    email = f"verify-{uuid.uuid4().hex[:10]}@example.test"
    password = "secret12345"

    registered = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "consent": True},
    )
    assert registered.status_code == 200, registered.text
    assert registered.json()["verificationRequired"] is True
    assert registered.json()["wbchatEnabled"] is True
    assert "pinly_session" not in registered.cookies

    # вход с верным паролем не авто-подтверждает при WB-гейте
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 403
    assert login.json()["detail"] == "email_not_verified"
    assert "pinly_session" not in login.cookies

    bad = client.post(
        "/api/auth/wbchat/start", json={"email": email, "password": "wrong-password"}
    )
    assert bad.status_code == 401

    started = client.post(
        "/api/auth/wbchat/start", json={"email": email, "password": password}
    )
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["alreadyVerified"] is False
    assert len(body["code"]) == wbchat.LINK_CODE_LEN
    code = body["code"]

    pending = client.post("/api/auth/wbchat/claim", json={"code": code})
    assert pending.status_code == 200 and pending.json() == {"status": "pending"}
    assert "pinly_session" not in pending.cookies

    # неверный код боту не подтверждает адрес и не гасит верный
    wrong_chat = _chat_id()
    asyncio.run(wbbot.handle_update(_message(wrong_chat, "/start WRONG123")))
    assert any("Код не подошёл" in item["text"] for item in sent["messages"])
    still_pending = client.post("/api/auth/wbchat/claim", json={"code": code})
    assert still_pending.status_code == 200 and still_pending.json() == {"status": "pending"}

    chat_id = _chat_id()
    asyncio.run(wbbot.handle_update(_message(chat_id, f"/start {code}")))
    with connection() as conn:
        user_row = conn.execute(
            "select id, email_verified from users where email = ?", (email,)
        ).fetchone()
    assert user_row["email_verified"] == 1
    assert wbchat.linked_chat(user_row["id"]) == chat_id
    assert any("Почта подтверждена" in item["text"] for item in sent["messages"])

    claimed = client.post("/api/auth/wbchat/claim", json={"code": code})
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["user"]["email"] == email
    assert claimed.json()["token"]
    assert "pinly_session" in claimed.cookies

    me = client.get(
        "/api/auth/me", cookies={"pinly_session": claimed.cookies["pinly_session"]}
    )
    assert me.status_code == 200 and me.json()["user"]["email"] == email

    assert client.post("/api/auth/wbchat/claim", json={"code": code}).status_code == 400

    signed_in = client.post("/api/auth/login", json={"email": email, "password": password})
    assert signed_in.status_code == 200
    again = client.post(
        "/api/auth/wbchat/start", json={"email": email, "password": password}
    )
    assert again.status_code == 200 and again.json() == {"alreadyVerified": True}
    client.cookies.clear()


def test_wbchat_disabled_falls_back_to_email(client, monkeypatch):
    """Без включённого бота и с выключенным почтовым кодом регистрация
    по-прежнему сразу выдаёт сессию, а start честно отвечает 503."""
    monkeypatch.setenv("PINLY_EMAIL_VERIFICATION", "0")
    monkeypatch.delenv("PINLY_WBCHAT_ENABLED", raising=False)
    monkeypatch.delenv("PINLY_WBCHAT_BOT_TOKEN", raising=False)
    email = f"fallback-{uuid.uuid4().hex[:10]}@example.test"

    registered = client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret12345", "consent": True},
    )
    assert registered.status_code == 200, registered.text
    data = registered.json()
    assert data["verificationRequired"] is False
    assert data["user"]["email"] == email
    assert "pinly_session" in registered.cookies

    start = client.post(
        "/api/auth/wbchat/start", json={"email": email, "password": "secret12345"}
    )
    assert start.status_code == 503
    assert start.json()["detail"] == "wbchat_disabled"
    client.cookies.clear()


def test_email_code_still_works_when_wbchat_enabled(client, enabled, monkeypatch):
    """Почтовый код остаётся запасным путём, когда WB-бот включён."""
    monkeypatch.setenv("PINLY_EMAIL_VERIFICATION", "1")
    email = f"mailfallback-{uuid.uuid4().hex[:10]}@example.test"

    registered = client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret12345", "consent": True},
    )
    assert registered.status_code == 200, registered.text
    assert registered.json()["verificationRequired"] is True
    code = mail.last_code(email)
    assert code

    verified = client.post("/api/auth/verify-email", json={"email": email, "code": code})
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == email
    assert "pinly_session" in verified.cookies
    client.cookies.clear()
