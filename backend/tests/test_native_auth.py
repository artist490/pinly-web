# Второй транспорт сессии: Authorization: Bearer рядом с cookie.
#
# Нативное приложение cookie-хранилища не имеет (и SameSite=lax кросс-доменные
# запросы не пропускает), поэтому токен приходит заголовком. Тесты держат обе
# стороны контракта: Bearer открывает ровно то же, что cookie, а cookie-путь
# сайта не меняется вовсе — иначе один клиент чинится ценой другого.

import time
import uuid

from backend import accounts, mail, session


def _email(prefix: str = "native") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.test"


def _verified(client) -> tuple[str, str, str]:
    """Зарегистрировать и подтвердить аккаунт. Возвращает (email, id, token)."""
    email = _email()
    assert client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret12345", "consent": True},
    ).status_code == 200
    verified = client.post(
        "/api/auth/verify-email", json={"email": email, "code": mail.last_code(email)}
    )
    assert verified.status_code == 200, verified.text
    client.cookies.clear()
    return email, verified.json()["user"]["id"], verified.json()["token"]


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_bearer_opens_me_without_cookie(client):
    email, user_id, token = _verified(client)
    assert token and token.count(".") == 2

    me = client.get("/api/auth/me", headers=_bearer(token))
    assert me.status_code == 200, me.text
    assert me.json()["user"]["id"] == user_id
    assert me.json()["user"]["email"] == email
    # cookie-джар пуст: вход состоялся именно заголовком
    assert client.cookies.get(session.SESSION_COOKIE) is None


def test_bearer_scheme_is_case_insensitive(client):
    _, user_id, token = _verified(client)
    for scheme in ("bearer", "BEARER", "Bearer"):
        me = client.get("/api/auth/me", headers={"Authorization": f"{scheme} {token}"})
        assert me.status_code == 200, scheme
        assert me.json()["user"]["id"] == user_id


def test_broken_or_foreign_bearer_is_401(client):
    _, _, token = _verified(client)
    # испорченная подпись
    broken = token[:-4] + "AAAA"
    assert client.get("/api/auth/me", headers=_bearer(broken)).status_code == 401
    # не Bearer-схема — заголовок не считается сессией
    assert client.get("/api/auth/me", headers={"Authorization": f"Basic {token}"}).status_code == 401
    # пустое значение после схемы
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer "}).status_code == 401


def test_cookie_transport_still_works(client):
    """Сайт ходит кукой — этот путь не должен измениться ни на байт."""
    email, user_id, token = _verified(client)
    me = client.get("/api/auth/me", cookies={session.SESSION_COOKIE: token})
    assert me.status_code == 200
    assert me.json()["user"]["id"] == user_id
    assert me.json()["user"]["email"] == email


def test_login_returns_token_and_still_sets_cookie(client):
    email, user_id, _ = _verified(client)
    login = client.post("/api/auth/login", json={"email": email, "password": "secret12345"})
    assert login.status_code == 200
    body = login.json()
    # форма ответа расширена, а не изменена: user на месте
    assert body["user"]["id"] == user_id
    assert body["token"].count(".") == 2
    # кука ставится как раньше — сайт разницы не замечает
    assert session.SESSION_COOKIE in login.cookies
    # и оба транспорта ведут к одной сессии
    assert client.get("/api/auth/me", headers=_bearer(body["token"])).status_code == 200
    client.cookies.clear()
    assert client.get(
        "/api/auth/me", cookies={session.SESSION_COOKIE: login.cookies[session.SESSION_COOKIE]}
    ).status_code == 200


def test_login_with_unverified_email_returns_no_token(client):
    """403 email_not_verified — сессии нет ни в куке, ни в теле."""
    email = _email("unverified")
    assert client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret12345", "consent": True},
    ).status_code == 200
    login = client.post("/api/auth/login", json={"email": email, "password": "secret12345"})
    assert login.status_code == 403
    assert "token" not in login.json()
    assert session.SESSION_COOKIE not in login.cookies


def test_logout_revokes_bearer_too(client):
    """Выход поднимает поколение сессий — Bearer обязан гаснуть так же, как кука."""
    _, _, token = _verified(client)
    assert client.get("/api/auth/me", headers=_bearer(token)).status_code == 200

    assert client.post("/api/auth/logout", headers=_bearer(token)).status_code == 200
    # подпись всё ещё верна, но sv в токене не совпадает с базой
    assert client.get("/api/auth/me", headers=_bearer(token)).status_code == 401
    client.cookies.clear()


def test_unverified_account_bearer_is_rejected(client):
    """Гейт email_verified живёт в current_user после session_payload — он
    обязан работать и для заголовка, а не только для куки."""
    email = _email("unverified-bearer")
    assert client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret12345", "consent": True},
    ).status_code == 200
    row = accounts.user_by_email(email)
    token = session.jwt_encode(
        {"sub": row["id"], "email": email, "sv": 0, "exp": time.time() + 3600}
    )
    assert client.get("/api/auth/me", headers=_bearer(token)).status_code == 401


def test_bearer_wins_over_stale_cookie(client):
    """Порядок транспортов — сначала заголовок: приложение не должно зависеть
    от чужой куки, случайно прилипшей к запросу."""
    _, first_id, first_token = _verified(client)
    _, second_id, second_token = _verified(client)
    me = client.get(
        "/api/auth/me",
        headers=_bearer(first_token),
        cookies={session.SESSION_COOKIE: second_token},
    )
    assert me.status_code == 200
    assert me.json()["user"]["id"] == first_id
    assert me.json()["user"]["id"] != second_id
    client.cookies.clear()


def test_cors_preflight_allows_authorization(client):
    """Префлайт Expo/Metro: без разрешения на Authorization приложение не
    авторизуется вовсе, даже с правильным токеном."""
    response = client.options(
        "/api/auth/me",
        headers={
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code in (200, 204), response.text
    allowed = response.headers.get("access-control-allow-headers", "").lower()
    assert "authorization" in allowed
    assert response.headers.get("access-control-allow-origin") == "http://localhost:8081"
    assert response.headers.get("access-control-allow-credentials") == "true"
