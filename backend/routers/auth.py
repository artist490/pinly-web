# Маршруты аккаунтов: /api/auth/* (вход, сессия, профиль, выгрузка, удаление).

import json
import sqlite3

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse

from .. import accounts, erasure, export_data, mail, password_reset, qrlogin, ratelimit, session, verification, wbchat
from ..deps import current_user, session_payload
from ..schemas import (
    ChangePasswordBody,
    DeleteAccountBody,
    DisplayNameBody,
    ForgotPasswordBody,
    LoginBody,
    QrStartBody,
    RegisterBody,
    ResendCodeBody,
    ResetPasswordBody,
    VerifyEmailBody,
    WbChatVerifyClaimBody,
    WbChatVerifyStartBody,
)

router = APIRouter()

CODE_MINUTES = verification.CODE_TTL_S // 60


def _send_code(background: BackgroundTasks, email: str, code: str | None) -> None:
    """Положить код в письмо. Лог/dev/capture не ходят в сеть — отправляем до
    ответа, чтобы код сразу был доступен тестам; Brevo — после ответа, чтобы
    регистрация не ждала чужой API.
    """
    if not code:
        return
    if mail.immediate():
        mail.send_code(email, code, CODE_MINUTES)
    else:
        background.add_task(mail.send_code, email, code, CODE_MINUTES)


@router.post("/api/auth/register")
def auth_register(
    body: RegisterBody, request: Request, response: Response, background: BackgroundTasks
) -> dict:
    """Аккаунт без сессии: сначала код на почту, затем /verify-email.

    Сессию здесь не выдаём намеренно: иначе чужой адрес можно занять, не
    имея к нему доступа, и получить права владельца по PINLY_OWNER_EMAIL.
    """
    ratelimit.rate_limit(request, "auth")
    verify = accounts.verification_required()
    row = accounts.register(
        body.email, body.password, body.display_name, body.consent, request.headers.get("user-agent")
    )
    if verify:
        _send_code(background, row["email"], verification.issue(row))
        # Клиент выбирает шаг подтверждения: при включённом WB-боте — через
        # чат, иначе по умолчанию код из письма, а не тупик с 503.
        return {
            "verificationRequired": True,
            "email": row["email"],
            "wbchatEnabled": wbchat.enabled(),
        }
    # Подтверждение отключено (PINLY_EMAIL_VERIFICATION=0 или не задан ключ
    # Brevo): адрес считается подтверждённым сразу, сессию выдаём здесь же —
    # вводить код нечего.
    token = session.set_session_cookie(
        request, response, row["id"], row["email"], row["session_version"]
    )
    return {
        "verificationRequired": False,
        "email": row["email"],
        "user": accounts.user_json(row),
        "token": token,
    }


@router.post("/api/auth/verify-email")
def auth_verify_email(
    body: VerifyEmailBody, request: Request, response: Response
) -> dict:
    """Проверить код и только теперь выдать сессию."""
    ratelimit.rate_limit(request, "auth-verify", limit=30, window_s=600.0)
    address = verification.normalise_email(body.email)
    ratelimit.rate_limit_key(f"verify-email:{address}", 10, 600.0)
    row = verification.consume(address, body.code.strip())
    # забаненный не должен получить даже куку: current_user его всё равно
    # отвергнет, но пусть отказ будет здесь, а не на каждом следующем запросе
    if row["is_blocked"]:
        raise HTTPException(403, "blocked")
    token = session.set_session_cookie(
        request, response, row["id"], row["email"], row["session_version"]
    )
    # token — для нативного приложения: у него нет cookie-хранилища, и он несёт
    # его в Authorization. Сайт поле игнорирует, сессия у него по-прежнему кука.
    return {"user": accounts.user_json(row), "token": token}


@router.post("/api/auth/resend-code")
def auth_resend_code(
    body: ResendCodeBody, request: Request, background: BackgroundTasks
) -> dict:
    """Повторное письмо. Ответ всегда одинаковый: по нему нельзя узнать,
    зарегистрирован адрес или нет. Частоту держат IP и адресный счётчик.
    """
    ratelimit.rate_limit(request, "auth-resend", limit=10, window_s=600.0)
    address = verification.normalise_email(body.email)
    if accounts.EMAIL_RE.match(address):
        ratelimit.rate_limit_key(f"resend-email:{address}", 3, 600.0)
        row = accounts.user_by_email(address)
        if row is not None and not row["email_verified"]:
            _send_code(background, address, verification.issue(row))
    return {"ok": True}


@router.get("/api/auth/dev/code")
def auth_dev_code(request: Request, email: str = "") -> dict:
    """E2E и локальный стенд: код последнего письма из памяти процесса.

    Двойной замок: транспорт обязан быть dev, а PINLY_ENV — не production.
    В проде оба условия дают 404, даже если переменную выставили по ошибке.
    """
    if mail.transport() != "dev" or mail.production():
        raise HTTPException(404, "not found")
    ratelimit.rate_limit(request, "auth-dev-code", limit=120, window_s=60.0)
    code = mail.last_code(email)
    if code is None:
        raise HTTPException(404, "no code")
    return {"code": code}


@router.post("/api/auth/login", response_model=None)
def auth_login(
    body: LoginBody, request: Request, response: Response, background: BackgroundTasks
) -> dict | JSONResponse:
    """Неверная пара — 401, перебор — 429: оба статуса обязаны появляться,
    иначе лимит обходится бесконечными 401."""
    ratelimit.rate_limit(request, "auth")
    # второй счётчик — по адресу, а не по IP: за прокси у всех один адрес, и
    # общий бакет превращал перебор в блокировку входа для всех сразу
    ratelimit.rate_limit_key(f"auth-email:{body.email.strip().lower()}", 20, 300.0)
    row = accounts.login(body.email, body.password)
    if not accounts.verification_required():
        # проверка отключена: аккаунт, оставшийся неподтверждённым раньше, доверием пользуется сразу
        accounts.mark_verified(row["id"])
        row = accounts.user_by_id(row["id"]) or row
    if not row["email_verified"]:
        # Пароль верный, но почта не подтверждена: шлём код и просим его
        # ввести, сессию не выдаём. Именно возвращаем 403, а не raise:
        # HTTPException теряет background-задачу, и при Brevo новое письмо
        # не уходило, хотя старый код уже был погашен.
        _send_code(background, row["email"], verification.issue(row))
        return JSONResponse(status_code=403, content={"detail": "email_not_verified"})
    token = session.set_session_cookie(
        request, response, row["id"], row["email"], row["session_version"]
    )
    return {"user": accounts.user_json(row), "token": token}


@router.post("/api/auth/wbchat/start")
def auth_wbchat_start(body: WbChatVerifyStartBody, request: Request) -> dict:
    """Начать подтверждение почты через WB Chat.

    Пароль обязателен: иначе, зная только чужой email, можно было бы получить
    код и подтвердить адрес. Ответ не раскрывает, подтверждён ли аккаунт, —
    для уже подтверждённого просто возвращаем alreadyVerified.
    """
    if not wbchat.enabled():
        raise HTTPException(503, "wbchat_disabled")
    ratelimit.rate_limit(request, "auth")
    ratelimit.rate_limit_key(f"auth-email:{body.email.strip().lower()}", 20, 300.0)
    row = accounts.login(body.email, body.password)
    if row["email_verified"]:
        return {"alreadyVerified": True}
    issued = wbchat.create_verification_code(row["id"])
    return {"alreadyVerified": False, **issued}


@router.post("/api/auth/wbchat/claim", response_model=None)
def auth_wbchat_claim(
    body: WbChatVerifyClaimBody, request: Request, response: Response
) -> dict | JSONResponse:
    """Забрать сессию после того, как бот погасил код подтверждения."""
    ratelimit.rate_limit(request, "auth-verify", limit=60, window_s=600.0)
    status, row = wbchat.claim_verification(body.code)
    if status == "pending":
        return {"status": "pending"}
    if status != "ok" or row is None:
        raise HTTPException(400, "invalid_code")
    if row["is_blocked"]:
        raise HTTPException(403, "blocked")
    token = session.set_session_cookie(
        request, response, row["id"], row["email"], row["session_version"]
    )
    return {"user": accounts.user_json(row), "token": token}


@router.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict:
    """Выход отзывает токен, а не только стирает куку: скопированная заранее
    кука перестаёт работать сразу, а не через 30 дней."""
    user_id = (session_payload(request) or {}).get("sub")
    if user_id and accounts.user_by_id(user_id) is not None:
        accounts.revoke_sessions(user_id)
    session.clear_session_cookie(response)
    return {"ok": True}


@router.get("/api/auth/me")
def auth_me(user: sqlite3.Row = Depends(current_user)) -> dict:
    return {"user": accounts.user_json(user)}


# --- вход по QR-коду (backend/qrlogin.py) ---


@router.post("/api/auth/qr/start")
def auth_qr_start(request: Request, body: QrStartBody | None = None) -> dict:
    """Новая заявка на вход. Без сессии: код показывает ещё не вошедший браузер.

    origin приходит от клиента, потому что за Next-прокси настоящий адрес сайта
    в заголовках не сохраняется (см. backend/qrlogin.py).
    """
    ratelimit.rate_limit(request, "qr-start", limit=30, window_s=60.0)
    origin = body.origin if body else ""
    # Фишинг: вредоносный сайт не должен получать валидный QR со своим адресом.
    # Если PINLY_PUBLIC_URL задан — принимаем только его.
    if not qrlogin.origin_allowed(origin):
        raise HTTPException(403, "origin_not_allowed")
    base = qrlogin.public_base_url(request, origin)
    data = qrlogin.start(
        base,
        request.headers.get("user-agent", ""),
        ratelimit.client_ip(request),
    )
    return {
        "token": data["token"],
        "expiresIn": data["expiresIn"],
        # адрес для телефона (уже с сетевым IP вместо localhost)
        "approveUrl": data["approveUrl"],
        "imageUrl": f"/api/auth/qr/{data['token']}/image.svg",
    }


@router.get("/api/auth/qr/{token}/image.svg")
def auth_qr_image(token: str, request: Request) -> Response:
    # Адрес берём из самой заявки: у картинки нет тела запроса, и origin
    # браузера восстановить здесь неоткуда.
    url = qrlogin.approve_url(token) or f"{qrlogin.public_base_url(request)}/qr/{token}"
    # no-store: код одноразовый, кэшировать его в браузере нельзя
    return Response(
        content=qrlogin.qr_svg(url),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/auth/qr/{token}/status")
def auth_qr_status(token: str) -> dict:
    """Опрос компьютера. Дешёвый и без сессии: он лишь сообщает состояние."""
    return {"status": qrlogin.status(token)}


@router.get("/api/auth/qr/{token}/context")
def auth_qr_context(
    token: str, user: sqlite3.Row = Depends(current_user)
) -> dict:
    """Что за браузер и IP просят вход. Только вошедшему: иначе токен из QR
    раскрывал бы чужой адрес любому, кто его отсканировал."""
    data = qrlogin.context(token)
    if data is None:
        raise HTTPException(404, "not found")
    return data


@router.post("/api/auth/qr/{token}/approve")
def auth_qr_approve(token: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Подтверждение с телефона. Только от вошедшего пользователя — иначе
    отсканированный чужой код давал бы вход кому угодно."""
    try:
        qrlogin.approve(token, user["id"])
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return {"status": "approved", "user": accounts.user_json(user)}


@router.post("/api/auth/qr/{token}/claim")
def auth_qr_claim(token: str, request: Request, response: Response) -> dict:
    """Компьютер забирает подтверждение и получает свою сессию."""
    ratelimit.rate_limit(request, "qr-claim", limit=30, window_s=60.0)
    user_id = qrlogin.claim(token)
    if not user_id:
        raise HTTPException(400, "not approved")
    row = accounts.user_by_id(user_id)
    # аккаунт могли удалить, забанить или он ещё не подтвердил почту
    # между подтверждением QR и выдачей сессии
    if row is None or row["is_blocked"] or not row["email_verified"]:
        raise HTTPException(401, "no session")
    # token в тело не кладём: claim — шаг настольного браузера, которому хватает
    # куки. Токен в JSON был бы доступен любому скрипту страницы, а выигрыша нет.
    session.set_session_cookie(request, response, row["id"], row["email"], row["session_version"])
    return {"user": accounts.user_json(row)}


@router.patch("/api/auth/me")
def auth_update_me(
    body: DisplayNameBody, user: sqlite3.Row = Depends(current_user)
) -> dict:
    return {"user": accounts.user_json(accounts.rename_user(user["id"], body.display_name))}


@router.post("/api/auth/avatar")
async def auth_avatar(
    request: Request,
    file: UploadFile = File(...),
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    ratelimit.rate_limit(request, "avatar", limit=10, window_s=3600.0)
    content = await file.read(accounts.MAX_AVATAR_BYTES + 1)
    return {"user": accounts.user_json(accounts.replace_avatar(user, content))}


@router.post("/api/auth/password/forgot")
def auth_password_forgot(
    body: ForgotPasswordBody, request: Request, background: BackgroundTasks
) -> dict:
    """Запросить ссылку сброса. Ответ всегда одинаковый: по нему нельзя
    узнать, зарегистрирован адрес или нет."""
    ratelimit.rate_limit(request, "auth-forgot", limit=10, window_s=600.0)
    if not mail.available():
        raise HTTPException(503, "email_unavailable")
    address = body.email.strip().lower()
    if accounts.EMAIL_RE.match(address):
        ratelimit.rate_limit_key(f"forgot-email:{address}", 3, 600.0)
        row = accounts.user_by_email(address)
        if row is not None:
            token = password_reset.issue(row)
            if token:
                url = f"{mail.public_url()}/reset-password?token={token}"
                minutes = password_reset.TTL_S // 60
                if mail.immediate():
                    mail.send_reset(address, url, minutes)
                else:
                    background.add_task(mail.send_reset, address, url, minutes)
    return {"ok": True}


@router.post("/api/auth/password/reset")
def auth_password_reset(
    body: ResetPasswordBody, request: Request, response: Response
) -> dict:
    """Сменить пароль по ссылке. Все прежние сессии гасятся."""
    ratelimit.rate_limit(request, "auth-reset", limit=10, window_s=600.0)
    password_reset.consume(body.token, body.new_password)
    session.clear_session_cookie(response)
    return {"ok": True}


@router.post("/api/auth/password")
def auth_change_password(
    body: ChangePasswordBody,
    request: Request,
    response: Response,
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    """Смена пароля. Старый пароль обязателен, все прежние сессии гасятся,
    включая текущую: человеку предложат войти заново с новым паролем."""
    ratelimit.rate_limit(request, "auth-password", limit=10, window_s=600.0)
    accounts.change_password(user, body.old_password, body.new_password)
    session.clear_session_cookie(response)
    return {"ok": True}


@router.delete("/api/auth/account")
def auth_delete_account(
    body: DeleteAccountBody,
    request: Request,
    response: Response,
    user: sqlite3.Row = Depends(current_user),
) -> dict:
    """Удаление аккаунта требует пароль: одной угнанной куки недостаточно."""
    ratelimit.rate_limit(request, "auth-delete", limit=5, window_s=600.0)
    if not accounts.verify_password(body.password, user["password_hash"]):
        # 400, а не 401: 401 на фронте означает «сессия протухла» и разлогинивает
        raise HTTPException(400, "bad_credentials")
    # 152-ФЗ: удаление аккаунта и персональных данных — строки, файлы и
    # векторы; каскад чужих таблиц собран в erasure.py.
    erasure.erase_account(user)
    session.clear_session_cookie(response)
    return {"ok": True}


@router.get("/api/auth/export")
def auth_export_data(
    request: Request,
    user: sqlite3.Row = Depends(current_user),
) -> Response:
    """Выгрузка своих данных одним JSON-файлом — право на переносимость.

    Отдаём вложением (Content-Disposition), чтобы браузер сохранил файл, а не
    показал JSON вкладкой. Никаких чужих данных и секретов аутентификации
    внутри нет — что именно попадает в файл, описано в export_data.py.
    """
    ratelimit.rate_limit(request, "auth-export", limit=5, window_s=600.0)
    payload = export_data.build_export(user)
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    filename = f"pinly-export-{user['id'][:8]}.json"
    return Response(
        content=body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
