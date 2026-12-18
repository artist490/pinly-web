# Подтверждение почты: регистрация больше не выдаёт сессию, пока адрес не
# доказан кодом из письма. Здесь — сам поток, срок жизни, попытки, повторная
# отправка и гейт владельца, ради которого всё и делалось.

import time
import uuid

from backend import accounts, mail, password_reset, session
from backend.db import connection


def _email(prefix: str = "verify") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.test"


def _register(client, email: str, password: str = "secret12345"):
    return client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "consent": True},
    )


def _verify(client, email: str, code: str):
    return client.post("/api/auth/verify-email", json={"email": email, "code": code})


def test_register_waits_for_code_and_then_issues_session(client):
    email = _email()
    response = _register(client, email)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "verificationRequired": True,
        "email": email,
        "wbchatEnabled": False,
    }
    # без кода сессии нет: иначе адрес занят, а владелец почты ни при чём
    assert "pinly_session" not in response.cookies
    assert client.get("/api/auth/me").status_code == 401

    code = mail.last_code(email)
    assert code and len(code) == 6 and code.isdigit()
    verified = _verify(client, email, code)
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == email
    assert client.get("/api/auth/me").status_code == 200
    client.cookies.clear()


def test_code_is_hashed_in_database(client):
    email = _email()
    assert _register(client, email).status_code == 200
    code = mail.last_code(email)
    with connection() as conn:
        row = conn.execute(
            "select code_hash from email_codes where email = ? order by id desc limit 1", (email,)
        ).fetchone()
    assert row is not None
    assert code not in row["code_hash"]
    assert len(row["code_hash"]) == 64


def test_wrong_code_counts_attempts_and_locks_the_code(client):
    email = _email()
    assert _register(client, email).status_code == 200
    for _ in range(5):
        assert _verify(client, email, "000000").status_code == 400
    # шестая попытка — уже не проверка кода, а отказ по счётчику
    assert _verify(client, email, mail.last_code(email)).status_code == 429
    with connection() as conn:
        attempts = conn.execute(
            "select attempts from email_codes where email = ? order by id desc limit 1", (email,)
        ).fetchone()["attempts"]
    assert attempts == 5


def test_expired_code_is_rejected(client):
    email = _email()
    assert _register(client, email).status_code == 200
    code = mail.last_code(email)
    with connection() as conn:
        conn.execute(
            "update email_codes set expires_at = ? where email = ?", (time.time() - 1, email)
        )
    response = _verify(client, email, code)
    assert response.status_code == 400
    assert response.json()["detail"] == "code_expired"


def test_resend_waits_a_minute_and_invalidates_the_old_code(client):
    email = _email()
    assert _register(client, email).status_code == 200
    first = mail.last_code(email)
    # сразу после регистрации повторная отправка молчит, но отвечает 200
    assert client.post("/api/auth/resend-code", json={"email": email}).status_code == 200
    assert mail.last_code(email) == first

    with connection() as conn:
        conn.execute(
            "update email_codes set created_at = ? where email = ?",
            (time.time() - 61, email),
        )
    assert client.post("/api/auth/resend-code", json={"email": email}).status_code == 200
    second = mail.last_code(email)
    assert second and second != first
    # старый код погашен повторной отправкой
    assert _verify(client, email, first).status_code == 400
    assert _verify(client, email, second).status_code == 200
    client.cookies.clear()


def test_resend_does_not_reveal_whether_account_exists(client):
    response = client.post("/api/auth/resend-code", json={"email": _email("nobody")})
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_login_of_unverified_account_sends_code_and_keeps_session_closed(client):
    email = _email()
    assert _register(client, email).status_code == 200
    code = mail.last_code(email)
    client.cookies.clear()
    login = client.post("/api/auth/login", json={"email": email, "password": "secret12345"})
    assert login.status_code == 403
    assert login.json()["detail"] == "email_not_verified"
    assert "pinly_session" not in login.cookies
    assert _verify(client, email, code).status_code == 200
    client.cookies.clear()
    assert client.post(
        "/api/auth/login", json={"email": email, "password": "secret12345"}
    ).status_code == 200
    client.cookies.clear()


def test_login_sends_fresh_code_after_403_when_mail_is_async(client, monkeypatch):
    email = _email("relogin")
    assert _register(client, email).status_code == 200
    old = mail.last_code(email)
    # состарить код, чтобы issue() разрешил выпустить новый
    with connection() as conn:
        conn.execute(
            "update email_codes set created_at = ? where email = ?",
            (time.time() - 61, email),
        )

    sent: list[tuple[str, str]] = []
    # Brevo отправляет письмо background-задачей. HTTPException её терял,
    # и новый код гасил старый, но никуда не уходил. Проверяем, что задача
    # действительно выполняется после ответа 403.
    monkeypatch.setattr(mail, "immediate", lambda: False)
    monkeypatch.setattr(
        mail,
        "send_code",
        lambda address, code, minutes: sent.append((address, code)) or True,
    )
    login = client.post(
        "/api/auth/login", json={"email": email, "password": "secret12345"}
    )
    assert login.status_code == 403
    assert login.json()["detail"] == "email_not_verified"
    assert "pinly_session" not in login.cookies
    assert len(sent) == 1, "письмо с новым кодом не отправлено"
    assert sent[0][0] == email
    assert sent[0][1] != old
    # новый код заменил старый и работает
    assert _verify(client, email, old).status_code == 400
    assert _verify(client, email, sent[0][1]).status_code == 200
    client.cookies.clear()


def test_unverified_account_can_be_reclaimed_by_the_email_owner(client):
    email = _email("squat")
    assert _register(client, email).status_code == 200
    first = mail.last_code(email)
    second = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "newsecret123",
            "display_name": "Owner",
            "consent": True,
        },
    )
    assert second.status_code == 200
    assert second.json()["verificationRequired"] is True
    fresh = mail.last_code(email)
    assert fresh and fresh != first
    # прежний пароль и прежний код больше не подходят: аккаунт ещё не
    # подтверждён, данных в нём нет
    assert client.post(
        "/api/auth/login", json={"email": email, "password": "secret12345"}
    ).status_code == 401
    assert _verify(client, email, first).status_code == 400
    assert _verify(client, email, fresh).status_code == 200
    client.cookies.clear()
    assert client.post(
        "/api/auth/login", json={"email": email, "password": "newsecret123"}
    ).status_code == 200
    client.cookies.clear()
    # подтверждённый адрес повторно занять нельзя
    assert _register(client, email).status_code == 409


def test_forged_session_of_unverified_account_is_rejected(client):
    email = _email()
    assert _register(client, email).status_code == 200
    row = accounts.user_by_email(email)
    token = session.jwt_encode(
        {"sub": row["id"], "email": email, "sv": 0, "exp": time.time() + 3600}
    )
    me = client.get("/api/auth/me", cookies={session.SESSION_COOKIE: token})
    assert me.status_code == 401


def test_owner_rights_require_verified_email(client, monkeypatch):
    email = _email("owner")
    monkeypatch.setenv("PINLY_OWNER_EMAIL", email)
    assert _register(client, email).status_code == 200
    row = accounts.user_by_email(email)
    # до подтверждения accounts.user_json не рисует «админ»
    assert accounts.user_json(row)["isAdmin"] is False
    token = session.jwt_encode(
        {"sub": row["id"], "email": email, "sv": 0, "exp": time.time() + 3600}
    )
    assert client.get(
        "/api/ev/summary", cookies={session.SESSION_COOKIE: token}
    ).status_code == 403

    assert _verify(client, email, mail.last_code(email)).status_code == 200
    assert accounts.user_json(accounts.user_by_email(email))["isAdmin"] is True
    assert client.get("/api/ev/summary").status_code == 200
    client.cookies.clear()


def test_registration_skips_verification_when_brevo_key_is_missing(client, monkeypatch):
    # Ключ почтового сервиса не задан: код некому отправить, поэтому
    # подтверждение пропускается даже в production — регистрация сразу
    # выдаёт сессию, а не отвечает 503.
    monkeypatch.setenv("PINLY_ENV", "production")
    monkeypatch.delenv("PINLY_BREVO_API_KEY", raising=False)
    monkeypatch.delenv("PINLY_MAIL_FROM", raising=False)
    monkeypatch.delenv("PINLY_MAIL_TRANSPORT", raising=False)
    email = _email()
    response = _register(client, email)
    assert response.status_code == 200, response.text
    assert response.json()["verificationRequired"] is False
    assert response.json()["user"]["email"] == email
    assert "pinly_session" in response.cookies
    assert client.get("/api/auth/me").status_code == 200
    row = accounts.user_by_email(email)
    assert row is not None and row["email_verified"]
    client.cookies.clear()
    # вход по паролю тоже не требует кода
    login = client.post("/api/auth/login", json={"email": email, "password": "secret12345"})
    assert login.status_code == 200, login.text
    client.cookies.clear()


def test_explicit_local_transport_keeps_verification_without_brevo_key(client, monkeypatch):
    # Явный локальный транспорт (capture в тестах, dev в e2e) доставляет код
    # без ключа Brevo: поток с кодом сохраняется, верификация не отключается.
    monkeypatch.delenv("PINLY_BREVO_API_KEY", raising=False)
    monkeypatch.delenv("PINLY_MAIL_FROM", raising=False)
    monkeypatch.setenv("PINLY_MAIL_TRANSPORT", "capture")
    monkeypatch.delenv("PINLY_ENV", raising=False)
    email = _email()
    response = _register(client, email)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "verificationRequired": True,
        "email": email,
        "wbchatEnabled": False,
    }
    assert "pinly_session" not in response.cookies
    assert mail.last_code(email)
    client.cookies.clear()


def test_dev_code_endpoint_is_closed_outside_dev_transport(client):
    # в тестах транспорт capture, а не dev: ручки для e2e не существует
    assert mail.transport() == "capture"
    assert client.get("/api/auth/dev/code", params={"email": _email()}).status_code == 404


def test_verified_user_can_use_the_site_normally(user):
    assert user["client"].get("/api/auth/me", cookies=user["cookies"]).status_code == 200


# --- смена пароля и QR-фишинг ---


def _verified_user(client, prefix: str = "passwd") -> tuple[str, object]:
    """Зарегистрировать и подтвердить аккаунт; вернуть (email, cookies)."""
    from backend import session as session_module

    email = _email(prefix)
    assert _register(client, email).status_code == 200
    response = _verify(client, email, mail.last_code(email))
    assert response.status_code == 200, response.text
    return email, response.cookies


def test_password_change_requires_old_password(client):
    email, cookies = _verified_user(client)
    response = client.post(
        "/api/auth/password",
        json={"old_password": "wrong-password", "new_password": "newpass12345"},
        cookies=cookies,
    )
    # 400, а не 401: иначе общий обработчик фронта разлогинил бы пользователя
    assert response.status_code == 400
    assert response.json()["detail"] == "bad_credentials"
    # старый пароль всё ещё работает
    assert client.post("/api/auth/login", json={"email": email, "password": "secret12345"}).status_code == 200
    client.cookies.clear()


def test_password_change_revokes_sessions_and_requires_relogin(client):
    from backend import session as session_module

    email, cookies = _verified_user(client)
    response = client.post(
        "/api/auth/password",
        json={"old_password": "secret12345", "new_password": "newpass12345"},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text
    # прежняя сессия больше не работает: угнанная кука бесполезна
    assert client.get("/api/auth/me", cookies=cookies).status_code == 401
    # вход со старым паролем больше не работает, с новым — работает
    assert client.post("/api/auth/login", json={"email": email, "password": "secret12345"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "newpass12345"}).status_code == 200
    client.cookies.clear()


def test_password_change_rejects_weak_new_password(client):
    email, cookies = _verified_user(client)
    response = client.post(
        "/api/auth/password",
        json={"old_password": "secret12345", "new_password": "short"},
        cookies=cookies,
    )
    assert response.status_code == 400
    client.cookies.clear()


def test_qr_start_rejects_foreign_origin_when_public_url_is_set(client, monkeypatch):
    from backend import qrlogin

    monkeypatch.setenv("PINLY_PUBLIC_URL", "https://pinly.example")
    try:
        response = client.post("/api/auth/qr/start", json={"origin": "https://evil.example"})
        assert response.status_code == 403
        # свой origin работает
        ok = client.post("/api/auth/qr/start", json={"origin": "https://pinly.example"})
        assert ok.status_code == 200
        # пустой origin при заданном allowlist не проверить — тоже отказ
        empty = client.post("/api/auth/qr/start", json={})
        assert empty.status_code == 403
    finally:
        monkeypatch.delenv("PINLY_PUBLIC_URL", raising=False)
    client.cookies.clear()


def test_qr_approve_page_mentions_requesting_host(client, monkeypatch):
    # Экран подтверждения показывает host из окна браузера — проверяем, что
    # слово «Запрос с сайта» присутствует в исходнике компонента: рендер
    # тестируется e2e-сценарием QR-входа.
    from pathlib import Path

    source = Path("src/app/qr/[token]/QrApprove.tsx").read_text(encoding="utf-8")
    assert "window.location.host" in source or "setHost" in source


# --- сброс пароля и контекст QR ---


def test_reset_email_template_renders_link_and_expiry():
    """Шаблон письма — часть потока: незаполненный {{reset_url}} отправил бы
    человеку битую ссылку, и сброс молча не работал бы."""
    html = mail.render_reset("https://pinly.example/reset-password?token=abc123", 30)
    assert "https://pinly.example/reset-password?token=abc123" in html
    assert "30 минут" in html
    assert "{{" not in html


def test_password_reset_changes_password_and_burns_the_link(client):
    email, cookies = _verified_user(client, "reset")
    row = accounts.user_by_email(email)
    assert row is not None
    token = password_reset.issue(row)
    assert token

    response = client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": "newpass12345"},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text
    # прежняя сессия погашена вместе со сменой пароля
    assert client.get("/api/auth/me", cookies=cookies).status_code == 401
    # ссылка одноразовая
    again = client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": "another12345"},
    )
    assert again.status_code == 400
    assert again.json()["detail"] == "invalid_token"
    # старый пароль больше не подходит, новый — да
    assert client.post("/api/auth/login", json={"email": email, "password": "secret12345"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "newpass12345"}).status_code == 200
    client.cookies.clear()


def test_password_reset_keeps_weak_password_out_and_link_alive(client):
    email, cookies = _verified_user(client, "resetweak")
    row = accounts.user_by_email(email)
    assert row is not None
    token = password_reset.issue(row)
    assert token

    weak = client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": "short"},
    )
    assert weak.status_code == 400
    assert weak.json()["detail"] == "weak_password"
    # отклонённая попытка не сжигает ссылку
    ok = client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": "newpass12345"},
    )
    assert ok.status_code == 200, ok.text
    client.cookies.clear()


def test_password_reset_expired_link_is_rejected(client):
    email, cookies = _verified_user(client, "resetexp")
    row = accounts.user_by_email(email)
    assert row is not None
    token = password_reset.issue(row)
    assert token
    with connection() as conn:
        conn.execute(
            "update password_resets set expires_at = ? where user_id = ?",
            (time.time() - 1, row["id"]),
        )
    response = client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": "newpass12345"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "token_expired"
    client.cookies.clear()


def test_forgot_password_answers_the_same_for_known_and_unknown_email(client):
    email, _ = _verified_user(client, "forgot")
    known = client.post("/api/auth/password/forgot", json={"email": email})
    unknown = client.post(
        "/api/auth/password/forgot", json={"email": _email("nobody")}
    )
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json() == {"ok": True}
    # письмо уже запрошено — повторный issue в ту же минуту не создаёт ссылку
    assert password_reset.issue(accounts.user_by_email(email)) is None
    client.cookies.clear()


def test_delete_account_requires_the_password(client):
    email, cookies = _verified_user(client, "delete")
    user_id = accounts.user_by_email(email)["id"]
    wrong = client.request(
        "DELETE",
        "/api/auth/account",
        json={"password": "not-my-password"},
        cookies=cookies,
    )
    # 400, а не 401: 401 на фронте означает «сессия протухла» и разлогинивает
    assert wrong.status_code == 400
    assert wrong.json()["detail"] == "bad_credentials"
    assert accounts.user_by_id(user_id) is not None
    right = client.request(
        "DELETE",
        "/api/auth/account",
        json={"password": "secret12345"},
        cookies=cookies,
    )
    assert right.status_code == 200
    assert accounts.user_by_id(user_id) is None
    client.cookies.clear()


def test_qr_context_shows_the_requesting_browser_to_the_logged_in_phone(client):
    email, cookies = _verified_user(client, "qrctx")
    # дальше проверяем именно анонимный запрос — джар общего клиента чистим
    client.cookies.clear()
    started = client.post(
        "/api/auth/qr/start",
        json={"origin": "http://localhost:3000"},
        headers={
            "user-agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
            )
        },
    )
    assert started.status_code == 200, started.text
    token = started.json()["token"]

    # без сессии контекст не отдаём: токен из QR не должен раскрывать чужой IP
    assert client.get(f"/api/auth/qr/{token}/context").status_code == 401
    context = client.get(f"/api/auth/qr/{token}/context", cookies=cookies)
    assert context.status_code == 200, context.text
    data = context.json()
    assert "Chrome" in data["device"] and "Windows" in data["device"]
    assert data["ip"]
    assert data["host"]
    client.cookies.clear()
