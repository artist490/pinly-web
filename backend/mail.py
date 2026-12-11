# Отправка писем подтверждения почты.
#
# Транспорты:
#   brevo   — HTTP API Brevo (прод): PINLY_BREVO_API_KEY + PINLY_MAIL_FROM;
#   log     — код печатается в лог, письмо не уходит (локалка без ключа);
#   dev     — то же плюс код можно забрать из /api/auth/dev/code (e2e, стенд);
#   capture — код складывается в память для pytest;
#   none    — доставка не настроена (прод без ключа Brevo): подтверждение
#             почты пропускается, регистрация сразу выдаёт сессию.
#
# В проде transport() никогда не возвращает log/dev/capture: даже явно
# выставленный PINLY_MAIL_TRANSPORT игнорируется, иначе код подтверждения
# утекал бы в журнал, который читают не только владелец. Поэтому без ключа
# Brevo в проде кода просто некому отправить — и проверка отключается
# (см. accounts.email_verification_required), а не блокирует регистрацию.
#
# Письмо отправляется либо синхронно (лог/dev/capture — без сети), либо в
# BackgroundTasks после ответа (brevo): регистрация не ждёт чужой API.

import html
import logging
import os
from pathlib import Path

import httpx

log = logging.getLogger("pinly.mail")

TEMPLATE = Path(__file__).resolve().parent / "templates" / "email" / "verify_code.html"
RESET_TEMPLATE = Path(__file__).resolve().parent / "templates" / "email" / "reset_password.html"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
TIMEOUT_S = 10.0
TRANSPORTS = ("brevo", "log", "dev", "capture")

# коды для локального стенда и тестов: email -> последний код. Живёт только
# в памяти процесса и только при transport() != brevo.
_codes: dict[str, str] = {}


def production() -> bool:
    return os.environ.get("PINLY_ENV", "").strip().lower() == "production"


def _api_key() -> str:
    return os.environ.get("PINLY_BREVO_API_KEY", "").strip()


def _sender() -> str:
    return os.environ.get("PINLY_MAIL_FROM", "").strip()


def transport() -> str:
    """Как доставляем письмо. Решение принимается на каждый вызов:
    .env.local загружается уже после импорта модулей.
    """
    explicit = os.environ.get("PINLY_MAIL_TRANSPORT", "").strip().lower()
    # в проде — только настоящая отправка; «тихие» транспорты закрыты
    if production():
        return "brevo" if explicit in ("", "brevo") and _api_key() and _sender() else "none"
    if explicit in TRANSPORTS:
        return explicit
    if _api_key() and _sender():
        return "brevo"
    return "log"


def available() -> bool:
    """Можем ли выдать код так, чтобы человек его получил."""
    return transport() in TRANSPORTS


def configured() -> bool:
    """Настоящая доставка через Brevo настроена: есть ключ и отправитель.

    Именно отсутствие ключа отключает подтверждение почты (см.
    accounts.email_verification_required): без него код некому отправить,
    и требовать его бессмысленно. Само по себе это ещё не отключает
    проверку: явные локальные транспорты (log/dev/capture) доставляют
    код без ключа — их отдельно учитывает explicit_local()."""
    return bool(_api_key() and _sender())


def explicit_local() -> bool:
    """Явно выбран локальный транспорт (log/dev/capture) вне прода.

    Такой контур код всё же доставляет — в журнал или в память процесса
    для стенда/e2e/тестов, — поэтому отсутствие ключа Brevo его не
    отключает. В production явный транспорт игнорируется (см. transport),
    и функция возвращает False."""
    if production():
        return False
    explicit = os.environ.get("PINLY_MAIL_TRANSPORT", "").strip().lower()
    return explicit in ("log", "dev", "capture")


def immediate() -> bool:
    """Транспорт без сети: код можно положить до ответа клиенту, и тесты
    не гоняются с фоновой задачей."""
    return transport() in ("log", "dev", "capture")


def public_url() -> str:
    """Адрес сайта для ссылки в письме: PINLY_PUBLIC_URL, затем тот же
    NEXT_PUBLIC_SITE_URL, что у фронтенда. Пусто — localhost только вне прода
    (в проде это явно видно в startup_check).
    """
    raw = os.environ.get("PINLY_PUBLIC_URL") or os.environ.get("NEXT_PUBLIC_SITE_URL") or ""
    return raw.strip().rstrip("/") or "http://localhost:3000"


def site_host() -> str:
    return public_url().split("://", 1)[-1].split("/", 1)[0]


def _render(template: Path, values: dict[str, str]) -> str:
    text = template.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def render(code: str, minutes: int) -> str:
    return _render(
        TEMPLATE,
        {
            "code": html.escape(code),
            "minutes": str(int(minutes)),
            "site_url": html.escape(public_url(), quote=True),
            "site_host": html.escape(site_host()),
        },
    )


def render_reset(url: str, minutes: int) -> str:
    return _render(
        RESET_TEMPLATE,
        {
            "reset_url": html.escape(url, quote=True),
            "minutes": str(int(minutes)),
            "site_url": html.escape(public_url(), quote=True),
            "site_host": html.escape(site_host()),
        },
    )


def _deliver(address: str, subject: str, html_content: str, text_content: str) -> bool:
    """Одна точка отправки через Brevo. Без ключа и отправителя — False."""
    api_key, sender = _api_key(), _sender()
    payload = {
        "sender": {
            "email": sender,
            "name": os.environ.get("PINLY_MAIL_FROM_NAME", "Pinly").strip() or "Pinly",
        },
        "to": [{"email": address}],
        "subject": subject,
        "htmlContent": html_content,
        "textContent": text_content,
    }
    try:
        res = httpx.post(
            BREVO_URL,
            headers={"api-key": api_key, "content-type": "application/json", "accept": "application/json"},
            json=payload,
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError as err:
        # тело ответа и адрес в лог не пишем: там персональные данные
        log.error("Brevo недоступен: %s", type(err).__name__)
        return False
    if res.status_code >= 400:
        log.error("Brevo отклонил письмо: HTTP %s", res.status_code)
        return False
    return True


def send_code(to_email: str, code: str, minutes: int) -> bool:
    """Отправить код. Ошибки не летят в запрос: аккаунт уже создан, и
    человек сможет запросить код ещё раз. Возвращает False только для лога.
    """
    mode = transport()
    address = to_email.strip().lower()
    if mode in ("dev", "capture"):
        _codes[address] = code
        if len(_codes) > 1000:
            _codes.clear()
        if mode == "dev":
            log.warning("DEV-код для %s: %s (письмо не отправлялось)", address, code)
        return True
    if mode == "log":
        # только вне прода: transport() закрывает этот путь при PINLY_ENV=production
        log.warning("код для %s: %s (transport=log, письмо не отправлялось)", address, code)
        return True
    if mode != "brevo":
        log.error("письмо для %s не отправлено: транспорт не настроен", address)
        return False

    return _deliver(
        address,
        f"Код подтверждения Pinly: {code}",
        render(code, minutes),
        (
            f"Код подтверждения Pinly: {code}. Он действует {int(minutes)} минут. "
            f"Если вы не регистрировались на {site_host()}, просто проигнорируйте письмо."
        ),
    )


def send_reset(to_email: str, url: str, minutes: int) -> bool:
    """Письмо со ссылкой сброса пароля.

    Сам токен в журнал не попадает даже на стенде: он даёт смену пароля, а
    логи читают не только владелец. Тестам токен возвращает password_reset.issue.
    """
    mode = transport()
    address = to_email.strip().lower()
    if mode in ("dev", "capture", "log"):
        log.warning("ссылка сброса пароля для %s не отправлена (transport=%s)", address, mode)
        return True
    if mode != "brevo":
        log.error("письмо для %s не отправлено: транспорт не настроен", address)
        return False

    return _deliver(
        address,
        "Сброс пароля Pinly",
        render_reset(url, minutes),
        (
            f"Сброс пароля Pinly: {url}\n\n"
            f"Ссылка действует {int(minutes)} минут и срабатывает один раз. "
            "Если вы не запрашивали сброс, просто проигнорируйте письмо — "
            "пароль останется прежним."
        ),
    )


def last_code(email: str) -> str | None:
    """Код из памяти процесса — только для dev/capture транспортов и e2e."""
    if transport() not in ("dev", "capture"):
        return None
    return _codes.get(email.strip().lower())


def startup_check() -> None:
    mode = transport()
    if mode == "none":
        log.warning(
            "почта не настроена: подтверждение почты отключено, регистрация "
            "сразу выдаёт сессию (нужны PINLY_BREVO_API_KEY и PINLY_MAIL_FROM, "
            "чтобы включить проверку)"
        )
    elif mode == "brevo":
        log.info("почта: Brevo API, отправитель %s", _sender())
    else:
        log.warning("почта: транспорт %s, коды пишутся в журнал — только для стенда", mode)
    if production() and not (os.environ.get("PINLY_PUBLIC_URL") or os.environ.get("NEXT_PUBLIC_SITE_URL")):
        log.warning("PINLY_PUBLIC_URL не задан: ссылка в письме ведёт на localhost")
