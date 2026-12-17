# Низкоуровневый HTTP-клиент Bot API WB Chat.
#
# Документация: https://chat.wb.ru/developers/bots/ и /developers/api/.
# Метод вызывается POST-ом на https://chat.wb.ru/v3/api/bot<токен>/<метод>;
# параметры — JSON, ответ — {"ok": true, "result": …} либо ошибка с HTTP-
# кодом. Токен стоит прямо в пути URL, поэтому он НЕ попадает ни в логи,
# ни в текст исключений: наружу отдаём только имя метода и код ошибки.
#
# Сеть здесь одна: long polling getUpdates и отправку сообщений зовёт
# backend/wbchat.py и backend/wbbot.py. Таймаут long polling больше
# обычного запроса, иначе соединение рвётся раньше, чем сервис ответит.

import asyncio
import logging
import os
import re

import httpx

from .sslctx import shared_ssl_context

log = logging.getLogger("pinly.wbchat_api")

DEFAULT_BASE = "https://chat.wb.ru/v3/api"
TIMEOUT_S = 20.0
# Сервис держит getUpdates до 50 с; клиент ждёт с запасом
POLL_TIMEOUT_S = 35.0
# Повторы на 429/5xx: сервис отвечает retry_after, дольше ждать не будем —
# задача очереди сама повторит позже
MAX_ATTEMPTS = 3
RETRY_WAIT_MAX_S = 10.0

# Токен стоит в пути URL. httpx/httpcore логируют запросы вместе с адресом,
# поэтому ставим фильтр на их логгеры: даже чужая строка лога не должна
# содержать секрет. Заменяем «/bot<токен>» на «/bot<token>».
_BOT_IN_URL = re.compile(r"(?i)(/bot)[^/\s\"']+")


def _redact(value: str) -> str:
    return _BOT_IN_URL.sub(r"\1<token>", value)


def _redact_arg(value):
    """Аргумент лога может быть не строкой, а httpx.URL (httpx пишет так
    URL запроса): __str__ объекта тоже обязан пройти через чистку."""
    if isinstance(value, str):
        return _redact(value)
    text = str(value)
    redacted = _redact(text)
    return redacted if redacted != text else value


class _RedactTokenFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(_redact_arg(a) for a in args)
        elif isinstance(args, dict):
            record.args = {key: _redact_arg(value) for key, value in args.items()}
        return True


# Фильтр на логгерах HTTP-клиентов, а не только на нашем: строка «HTTP
# Request: POST …» приходит именно от httpx.
for _http_logger in ("httpx", "httpx2", "httpcore"):
    logging.getLogger(_http_logger).addFilter(_RedactTokenFilter())


class WbChatError(RuntimeError):
    """Ошибка Bot API без URL и токена в тексте — безопасна для лога."""

    def __init__(self, method: str, code: int | str, description: str = "") -> None:
        self.method = method
        self.code = code
        self.description = _redact(description)
        super().__init__(f"wbchat {method}: {code} {self.description}".strip())


def _base() -> str:
    # Хвостовой слэш убираем: путь собирается как f"{base}/bot{token}/{method}"
    return (os.environ.get("PINLY_WBCHAT_API_BASE") or DEFAULT_BASE).strip().rstrip("/")


def _token() -> str:
    return os.environ.get("PINLY_WBCHAT_BOT_TOKEN", "").strip()


async def call(method: str, params: dict | None = None, *, timeout: float = TIMEOUT_S):
    """Вызвать метод Bot API. Возвращает result из ответа.

    Повторяет вызов при 429 (ждёт retry_after) и 500/502 (короткая пауза);
    400/401/403/404 не повторяются: это ошибка запроса или прав.
    """
    token = _token()
    if not token:
        raise WbChatError(method, "no_token", "токен не задан")
    url = f"{_base()}/bot{token}/{method}"
    payload = params or {}
    attempt = 0
    while True:
        attempt += 1
        try:
            async with httpx.AsyncClient(
                verify=shared_ssl_context(), timeout=timeout
            ) as client:
                res = await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            # exc несёт URL с токеном: тип исключения достаточно для диагностики
            raise WbChatError(method, "network", type(exc).__name__) from None
        try:
            data = res.json()
        except ValueError:
            data = {}
        if res.status_code == 200 and isinstance(data, dict) and data.get("ok") is True:
            return data.get("result")
        description = ""
        code: int | str = res.status_code
        if isinstance(data, dict):
            description = _redact(str(data.get("description") or ""))[:200]
            if data.get("error_code") is not None:
                code = data["error_code"]
        if attempt < MAX_ATTEMPTS and res.status_code in (429, 500, 502):
            wait = 1.0
            if res.status_code == 429 and isinstance(data, dict):
                retry = (data.get("parameters") or {}).get("retry_after")
                if isinstance(retry, (int, float)) and retry >= 0:
                    wait = min(float(retry), RETRY_WAIT_MAX_S)
            elif res.status_code == 502:
                wait = min(float(attempt), 5.0)
            log.warning("wbchat %s: HTTP %s, повтор через %.1f с", method, res.status_code, wait)
            await asyncio.sleep(wait)
            continue
        raise WbChatError(method, code, description)


async def get_updates(
    offset: int | None = None,
    timeout: int = 25,
    allowed: tuple[str, ...] = ("message", "callback_query"),
) -> list[dict]:
    params: dict = {
        "timeout": max(0, min(int(timeout), 50)),
        "limit": 50,
        "allowed_updates": list(allowed),
    }
    if offset is not None:
        params["offset"] = int(offset)
    result = await call("getUpdates", params, timeout=max(POLL_TIMEOUT_S, timeout + 10.0))
    if not isinstance(result, list):
        return []
    return [item for item in result if isinstance(item, dict)]


async def send_message(
    chat_id: int,
    text: str,
    reply_markup: dict | None = None,
    *,
    disable_notification: bool = False,
):
    params: dict = {"chat_id": int(chat_id), "text": text[:4096]}
    if reply_markup is not None:
        params["reply_markup"] = reply_markup
    if disable_notification:
        params["disable_notification"] = True
    return await call("sendMessage", params)


async def edit_message_text(
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: dict | None = None,
):
    params: dict = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "text": text[:4096],
    }
    if reply_markup is not None:
        params["reply_markup"] = reply_markup
    return await call("editMessageText", params)


async def answer_callback_query(
    callback_query_id: str,
    text: str | None = None,
    *,
    show_alert: bool = False,
):
    params: dict = {"callback_query_id": str(callback_query_id)}
    if text:
        params["text"] = text[:200]
    if show_alert:
        params["show_alert"] = True
    return await call("answerCallbackQuery", params)
