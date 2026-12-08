# Право на переносимость (152-ФЗ) и настройки уведомлений.
#
# Проверяем не форму JSON целиком, а то, что обещает продукт:
#  * выгрузка содержит свои данные и не содержит чужих;
#  * выгрузка не отдаёт секретов аутентификации;
#  * выключенный тип уведомлений не создаётся вовсе;
#  * настройки изолированы по пользователю.

from conftest import PNG, upload


def _as_user(client, register, **fields):
    """Фикстура user — словарь; register возвращает ответ. Приводим к одному
    виду, чтобы вспомогательные функции (upload) работали с обоими."""
    response = register(**fields)
    return {
        "client": client,
        "id": response.json()["user"]["id"],
        "cookies": response.cookies,
    }


def test_export_contains_own_data_and_no_secrets(client, user):
    cookies = user["cookies"]
    me = client.get("/api/auth/me", cookies=cookies).json()["user"]
    pin = upload(user, content=PNG, title="Мой пин").json()["pin"]
    client.put(f"/api/likes/{pin['id']}", cookies=cookies)

    res = client.get("/api/auth/export", cookies=cookies)
    assert res.status_code == 200
    # Файл-вложение, а не JSON вкладкой
    assert "attachment" in res.headers["content-disposition"]
    data = res.json()

    assert data["exportVersion"] >= 1
    assert data["profile"]["email"] == me["email"]
    assert any(p["id"] == pin["id"] for p in data["pins"])
    assert any(like["pinId"] == pin["id"] for like in data["likes"])
    # Секретов аутентификации в выгрузке нет
    assert "password" not in data["profile"]
    assert "password_hash" not in data["profile"]


def test_export_does_not_include_other_users_pins(client, user, register):
    other = _as_user(client, register, display_name="Сосед")
    other_pin = upload(other, content=PNG, title="Чужой пин").json()["pin"]

    data = client.get("/api/auth/export", cookies=user["cookies"]).json()
    ids = {p["id"] for p in data["pins"]}
    assert other_pin["id"] not in ids


def test_export_requires_session(client):
    assert client.get("/api/auth/export").status_code == 401


def test_notification_prefs_default_to_enabled(client, user):
    prefs = client.get("/api/notifications/prefs", cookies=user["cookies"]).json()["prefs"]
    assert prefs["like"] is True
    assert prefs["follow"] is True


def test_disabled_type_is_not_created(client, user, register):
    """Выключенный «like» не должен порождать уведомление вообще."""
    actor = _as_user(client, register, display_name="Фанат")
    pin = upload(user, content=PNG, title="Пин для лайка").json()["pin"]

    # Выключаем лайки у владельца пина
    saved = client.put(
        "/api/notifications/prefs",
        json={"prefs": {"like": False}},
        cookies=user["cookies"],
    ).json()["prefs"]
    assert saved["like"] is False

    # Другой пользователь лайкает пин
    client.put(f"/api/likes/{pin['id']}", cookies=actor["cookies"])

    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    assert not any(item["type"] == "like" for item in items)


def test_enabled_type_still_notifies(client, user, register):
    """Контроль к предыдущему: с включённым типом уведомление приходит."""
    actor = _as_user(client, register, display_name="Фанат")
    pin = upload(user, content=PNG, title="Пин для лайка").json()["pin"]

    client.put(f"/api/likes/{pin['id']}", cookies=actor["cookies"])

    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    assert any(item["type"] == "like" for item in items)


def test_unknown_pref_type_is_ignored(client, user):
    prefs = client.put(
        "/api/notifications/prefs",
        json={"prefs": {"not_a_real_type": False}},
        cookies=user["cookies"],
    ).json()["prefs"]
    assert "not_a_real_type" not in prefs


def test_prefs_are_per_user(client, user, register):
    other = _as_user(client, register, display_name="Другой")
    client.put(
        "/api/notifications/prefs",
        json={"prefs": {"comment": False}},
        cookies=user["cookies"],
    )
    other_prefs = client.get(
        "/api/notifications/prefs", cookies=other["cookies"]
    ).json()["prefs"]
    assert other_prefs["comment"] is True
