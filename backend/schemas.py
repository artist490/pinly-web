# Модели запросов: весь JSON, который принимает бэкенд, собран здесь.
#
# Ключи намеренно такие, какие присылает клиент: часть в snake_case (историче-
# ские эндпоинты аккаунтов и досок), часть в camelCase (чаты). Переименование
# ломает фронтенд, поэтому это контракт, а не стиль.
#
# Проверки, у которых есть свой HTTP-код (400 invalid_email, 413 pin_data too
# large, 401 bad_credentials), живут не в валидаторах pydantic, а рядом с
# вызывающим кодом: pydantic умеет только 422, а клиент ожидает другие статусы.

import json
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, ValidationError

# Потолок снапшота карточки пина: и в доске, и в сообщении это одна запись,
# разрастаться ей некуда.
MAX_PIN_DATA_BYTES = 64 * 1024
# pin_id подчинён тому же лимиту, что и колонки событий: длинные строки — это
# чужие id, а не наши (наши умещаются с запасом).
MAX_PIN_ID_LEN = 128


class RegisterBody(BaseModel):
    email: str
    password: str
    display_name: str = ""
    consent: bool = False


class LoginBody(BaseModel):
    email: str
    password: str


class VerifyEmailBody(BaseModel):
    """Код из письма. Формат проверяет verification.consume: 400, не 422."""

    email: str
    code: str


class ResendCodeBody(BaseModel):
    email: str


class WbChatVerifyStartBody(BaseModel):
    """Подтверждение почты через WB Chat: пара email+password, как у входа."""

    email: str
    password: str


class WbChatVerifyClaimBody(BaseModel):
    """Одноразовый код, который человек отправил боту командой /start."""

    code: str


class ChangePasswordBody(BaseModel):
    """Смена пароля требует старый: угнанная сессия без него бессильна."""

    old_password: str
    new_password: str


class ForgotPasswordBody(BaseModel):
    """Запрос ссылки сброса. Ответ не зависит от того, есть ли аккаунт."""

    email: str


class ResetPasswordBody(BaseModel):
    """Новый пароль по одноразовой ссылке из письма."""

    token: str
    new_password: str


class DeleteAccountBody(BaseModel):
    """Удаление требует пароль: угнанная кука не должна стирать аккаунт."""

    password: str


class DisplayNameBody(BaseModel):
    display_name: str


class PrefsBody(BaseModel):
    """Настройки уведомлений: тип -> включено. Неизвестные типы бэкенд
    игнорирует, поэтому здесь просто словарь, а не перечисление."""

    prefs: dict[str, bool]


class QrStartBody(BaseModel):
    """Вход по QR: браузер сообщает свой origin.

    Бэкенд за Next-прокси видит адресом 127.0.0.1:8000, поэтому настоящий
    адрес сайта (и порт) из запроса не восстановить. Клиент присылает его сам,
    а сервер лишь подставляет сетевой IP вместо localhost.
    """

    origin: str = ""


class AIBoardBody(BaseModel):
    """Сборка доски по теме: название доски и описание темы словами.
    limit — сколько пинов подобрать (клиент покажет предпросмотр)."""

    title: str
    prompt: str
    limit: int = 12
    is_secret: bool = False


class BoardTitleBody(BaseModel):
    title: str
    is_secret: bool = False
    # «создать, если ещё нет»: стартовые доски клиент заводит при первом
    # входе, и без этого флага двойное монтирование (StrictMode, две вкладки)
    # плодило копии «Идеи для дома»
    if_missing: bool = False


class CommentBody(BaseModel):
    text: str
    parent_id: str | None = None


class BoardPostBody(BaseModel):
    text: str = ""


class BoardCollaboratorBody(BaseModel):
    user_id: str


class ReportBody(BaseModel):
    target_type: str
    target_id: str
    reason: str


class AppealBody(BaseModel):
    pin_id: str
    text: str = ""


class AppealResolveBody(BaseModel):
    action: str


class ResolveBody(BaseModel):
    action: str


# Действия админки (backend/admin.py): одно поле action, допустимые значения
# проверяет сервис — у каждого свой HTTP-код ошибки, как у модерации.
class AdminUserActionBody(BaseModel):
    action: str  # block | unblock | verify | unverify | delete


class AdminPinActionBody(BaseModel):
    action: str  # hide | unhide | delete


class AdminGroupActionBody(BaseModel):
    action: str  # hide | unhide | delete


class AdminCommentActionBody(BaseModel):
    action: str = "delete"


class AdminJobActionBody(BaseModel):
    action: str  # retry | cancel | delete


class GroupCreateBody(BaseModel):
    title: str
    description: str = ""
    category: str = ""


class GroupUpdateBody(BaseModel):
    title: str
    description: str = ""
    category: str = ""


class GroupRoleBody(BaseModel):
    role: str


class ChatStartBody(BaseModel):
    userId: str


class ChatMessageBody(BaseModel):
    kind: str = "text"
    text: str | None = None
    pinId: str | None = None
    pinData: dict | None = None


class PinUpdateBody(BaseModel):
    title: str | None = None
    description: str | None = None
    category: str | None = None
    tags: list[str] | None = None


class MediaUrlBody(BaseModel):
    url: str
    title: str = ""
    width: int = 0
    height: int = 0


class PinFromUrlBody(BaseModel):
    # legacy-клиент передаёт source_url картинки; новый — page_url страницы,
    # из которой сервер сам достанет og:image/название/размеры
    source_url: str = ""
    page_url: str = ""
    title: str = ""
    description: str = ""
    category: str = ""
    tags: list[str] = []
    width: int = 0
    height: int = 0


class PinCard(BaseModel):
    """Каркас снапшота карточки пина (доска и сообщение чата — одно и то же).

    Строгая проверка типов: кривая запись ломает отрисовку (next/image
    требует размеры) и превращается в мусор на годы, а чинить потом нечем.
    """

    model_config = ConfigDict(strict=True, extra="allow")

    id: str
    title: str
    width: int
    height: int


# Поля-ссылки снапшота: карточка приходит от клиента, а рисуется у чужих
# людей (публичная доска, сообщение чата). Схема должна остаться ссылкой —
# иначе «источник» превращается в javascript: или data: и ждёт первого
# компонента, который выведет его в href.
URL_FIELDS = ("sourceUrl", "pageUrl", "authorAvatar", "url", "licenseUrl")
ALLOWED_URL_PREFIXES = ("http://", "https://", "/")


def _check_url(value) -> None:
    if value is None:
        return
    if not isinstance(value, str) or not value.startswith(ALLOWED_URL_PREFIXES):
        raise HTTPException(400, "invalid pin_data")


def check_url_fields(card: dict) -> None:
    for field in URL_FIELDS:
        _check_url(card.get(field))
    # Носители лежат внутри карточки и доезжают до чужой доски тем же
    # бороздом, что и обложка: их схемы проверяются точно так же, иначе
    # снапшот принёс бы javascript: или data: в обход проверки.
    for slide in card.get("slides") or []:
        if isinstance(slide, dict):
            for field in ("url", "posterUrl"):
                _check_url(slide.get(field))


def pin_card_json(card: Any, pin_id: str) -> str:
    """Проверить карточку и вернуть JSON для хранения."""
    if not isinstance(card, dict):
        raise HTTPException(400, "invalid pin_data")
    try:
        raw = json.dumps(card, ensure_ascii=False)
    except (TypeError, ValueError):
        raise HTTPException(400, "invalid pin_data")
    if len(raw.encode("utf-8")) > MAX_PIN_DATA_BYTES:
        raise HTTPException(413, "pin_data too large")
    try:
        PinCard.model_validate(card)
    except ValidationError:
        raise HTTPException(400, "invalid pin_data")
    if card.get("id") != pin_id:
        raise HTTPException(400, "invalid pin_data")
    check_url_fields(card)
    return raw


def chat_pin_card_json(pin_id: str | None, card: dict | None) -> str:
    """Снапшот пина в сообщении: id проверяется раньше, он приходит отдельно."""
    if not pin_id or not isinstance(pin_id, str) or len(pin_id) > MAX_PIN_ID_LEN:
        raise HTTPException(400, "invalid pin_id")
    if card is None:
        raise HTTPException(400, "pin_data required")
    return pin_card_json(card, pin_id)
