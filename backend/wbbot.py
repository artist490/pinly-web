# Команды и кнопки WB Chat-бота Pinly.
#
# Один бот обслуживает и обычных людей, и владельца:
#   • личный чат: /start КОД — привязка аккаунта, /status, /stop, /help;
#   • владелец (email из PINLY_OWNER_EMAIL, привязанный чат): /admin,
#     /reports, /appeals и кнопки вердиктов под карточками.
#
# Доставка обновлений — long polling getUpdates (backend/wbchat_api.py):
# публичный вебхук не нужен, бот работает и за NAT. Цикл поднимается в
# lifespan backend/server.py только при wbchat.enabled().
#
# Безопасность: команды и кнопки принимаются только из личного чата и только
# от привязанного аккаунта; админ-права проверяются по тому же email
# владельца, что у панели (deps.is_admin_email), без локального обхода.
# Токен бота в тексты и логи не попадает (см. wbchat_api).

import asyncio
import logging

from fastapi import HTTPException

from . import admin, moderation, wbchat, wbchat_api
from .deps import is_admin_email

log = logging.getLogger("pinly.wbbot")

POLL_TIMEOUT_S = 25
ERROR_BACKOFF_S = 5.0
MAX_ITEMS = 5  # сколько карточек жалоб/апелляций показывать за раз

HELP = (
    "Pinly-бот.\n"
    "/start — привязать аккаунт по коду из настроек\n"
    "/status — состояние привязки\n"
    "/stop — отвязать этот чат\n"
    "/help — эта справка"
)
ADMIN_HELP = (
    "Админ-команды:\n"
    "/admin — сводка и очередь\n"
    "/reports — открытые жалобы\n"
    "/appeals — открытые апелляции"
)


def _kb(rows: list[list[dict]]) -> dict:
    return {"inline_keyboard": rows}


def _btn(text: str, data: str, style: str | None = None) -> dict:
    button = {"text": text, "callback_data": data}
    if style:
        # WB Chat понимает цвета primary/success/danger; в Telegram-подобном
        # API лишнее поле просто игнорируется, но мы его не шлём без нужды
        button["style"] = style
    return button


def _is_admin(user) -> bool:
    return bool(
        user
        and not user["is_blocked"]
        and user["email_verified"]
        and is_admin_email(user["email"])
    )


def _account_label(user) -> str:
    return (user["display_name"] or "") or user["email"]


def _settings_hint() -> str:
    return f"{wbchat.public_url()}/settings"


# --- админские экраны ---


def _overview_payload() -> tuple[str, dict]:
    data = admin.overview()
    users = data["users"]
    pins = data["pins"]
    jobs = data["jobs"]
    reports_open = data["reportsOpen"]
    appeals_open = data["appealsOpen"]
    text = "\n".join(
        [
            "Pinly · админка",
            f"Пользователи: {users['total']} (+{users['new7d']} за 7 дней)",
            f"Пины: {pins['total']} (+{pins['new7d']}), на проверке: {pins['processing']}",
            f"Открытые жалобы: {reports_open}",
            f"Открытые апелляции: {appeals_open}",
            f"Очередь задач: {jobs['queued']}, сбоев: {jobs['failed']}",
        ]
    )
    markup = _kb(
        [
            [
                _btn(f"Жалобы ({reports_open})", "adm:reports"),
                _btn(f"Апелляции ({appeals_open})", "adm:appeals"),
            ],
            [_btn("Обновить", "adm:overview", "primary")],
        ]
    )
    return text, markup


def _report_markup(report: dict) -> dict:
    rid = report["id"]
    if report["targetType"] == "pin":
        rows = [
            [
                _btn("Скрыть пин", f"adm:r:{rid}:hide_pin", "danger"),
                _btn("Отклонить", f"adm:r:{rid}:dismiss", "success"),
            ],
            [_btn("Забанить автора", f"adm:r:{rid}:ban_user", "danger")],
        ]
    else:
        rows = [
            [
                _btn("Забанить", f"adm:r:{rid}:ban_user", "danger"),
                _btn("Отклонить", f"adm:r:{rid}:dismiss", "success"),
            ]
        ]
    return _kb(rows)


def _report_text(report: dict) -> str:
    target = report.get("target") or {}
    title = target.get("title") or "—"
    lines = [
        f"Жалоба {report['id'][:8]}",
        f"Цель: {report['targetType']} «{title}»",
        f"Причина: {report['reason']}",
    ]
    if report.get("autoReview"):
        detail = report.get("detail")
        lines.append("Авто-модерация" + (f": {detail}" if detail else ""))
    return "\n".join(lines)


async def _send_reports(chat_id: int) -> None:
    reports = moderation.open_reports(limit=MAX_ITEMS)
    if not reports:
        await wbchat_api.send_message(chat_id, "Открытых жалоб нет.")
        return
    await wbchat_api.send_message(
        chat_id, f"Открытые жалобы: последние {len(reports)}. Вердикт — кнопкой под карточкой."
    )
    for report in reports:
        await wbchat_api.send_message(
            chat_id, _report_text(report), _report_markup(report)
        )


def _appeal_markup(appeal: dict) -> dict:
    aid = appeal["id"]
    return _kb(
        [
            [
                _btn("Восстановить", f"adm:a:{aid}:restore", "success"),
                _btn("Оставить скрытым", f"adm:a:{aid}:keep", "danger"),
            ]
        ]
    )


def _appeal_text(appeal: dict) -> str:
    lines = [
        f"Апелляция {appeal['id'][:8]}",
        f"Автор: {appeal['author']}",
        f"Пин: «{appeal['pinTitle'] or '—'}»",
    ]
    if appeal.get("text"):
        lines.append(f"Пояснение: {appeal['text']}")
    return "\n".join(lines)


async def _send_appeals(chat_id: int) -> None:
    appeals = moderation.open_appeals(limit=MAX_ITEMS)
    if not appeals:
        await wbchat_api.send_message(chat_id, "Открытых апелляций нет.")
        return
    await wbchat_api.send_message(
        chat_id,
        f"Открытые апелляции: последние {len(appeals)}. Вердикт — кнопкой под карточкой.",
    )
    for appeal in appeals:
        await wbchat_api.send_message(chat_id, _appeal_text(appeal), _appeal_markup(appeal))


# --- входящие сообщения ---


async def _on_message(msg: dict) -> None:
    chat = msg.get("chat") or {}
    # Группы и каналы не обслуживаем: привязка и админ-действия — только в личке
    if chat.get("type") != "private":
        return
    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        # Свободный текст в личке — короткая подсказка, а не молчание
        await wbchat_api.send_message(
            int(chat["id"]),
            "Я понимаю команды: /start, /status, /stop, /help.",
        )
        return
    chat_id = int(chat["id"])
    head, _, rest = text.partition(" ")
    command = head.split("@", 1)[0].lower()
    arg = rest.strip()
    user = wbchat.user_of_chat(chat_id)

    if command == "/start":
        if arg:
            result, linked = wbchat.link_from_code(chat_id, arg)
            if result == "ok" and linked is not None:
                lines = [
                    f"Готово: чат привязан к аккаунту «{_account_label(linked)}».",
                    "Сюда будут приходить уведомления Pinly.",
                    "Отвязать чат можно командой /stop.",
                ]
                if _is_admin(linked):
                    lines.append("\n" + ADMIN_HELP)
                await wbchat_api.send_message(chat_id, "\n".join(lines))
            else:
                # Не код привязки — возможно, это код подтверждения почты:
                # человек мог выбрать в приложении «Подтвердить через WB Chat».
                verify_result, verified = wbchat.verify_email_from_code(chat_id, arg)
                if verify_result == "ok" and verified is not None:
                    await wbchat_api.send_message(
                        chat_id,
                        "\n".join(
                            [
                                f"Почта подтверждена. Чат привязан к аккаунту «{_account_label(verified)}».",
                                "Вернитесь в приложение — вход завершится автоматически.",
                                "Уведомления Pinly будут приходить сюда. Отвязать чат: /stop.",
                            ]
                        ),
                    )
                else:
                    await wbchat_api.send_message(
                        chat_id,
                        "Код не подошёл: он неверный, уже использован или истёк. "
                        f"Новый код — в приложении или настройках: {_settings_hint()}",
                    )
            return
        if user is not None:
            lines = [
                f"Чат привязан к аккаунту «{_account_label(user)}».",
                "Уведомления приходят сюда. /help — что я умею.",
            ]
            if _is_admin(user):
                lines.append("\n" + ADMIN_HELP)
            await wbchat_api.send_message(chat_id, "\n".join(lines))
        else:
            await wbchat_api.send_message(
                chat_id,
                "Привет! Это бот Pinly.\n"
                f"Чтобы получать уведомления, откройте настройки {_settings_hint()} "
                "и отправьте сюда код командой /start КОД.",
            )
        return

    if command in ("/help", "/start_help"):
        text_out = HELP + ("\n\n" + ADMIN_HELP if _is_admin(user) else "")
        await wbchat_api.send_message(chat_id, text_out)
        return

    if command == "/status":
        if user is None:
            await wbchat_api.send_message(
                chat_id,
                f"Чат не привязан. Получите код в настройках: {_settings_hint()}",
            )
        else:
            note = " · админ-доступ есть" if _is_admin(user) else ""
            await wbchat_api.send_message(
                chat_id, f"Чат привязан к аккаунту «{_account_label(user)}»{note}."
            )
        return

    if command in ("/stop", "/unlink"):
        if user is None:
            await wbchat_api.send_message(chat_id, "Этот чат и так не привязан.")
        else:
            wbchat.unlink_user(user["id"])
            await wbchat_api.send_message(
                chat_id, "Чат отвязан. Уведомления Pinly больше не приходят."
            )
        return

    if command in ("/admin", "/reports", "/appeals"):
        if not _is_admin(user):
            await wbchat_api.send_message(chat_id, "Команда только для владельца Pinly.")
            return
        if command == "/admin":
            overview_text, overview_markup = _overview_payload()
            await wbchat_api.send_message(chat_id, overview_text, overview_markup)
        elif command == "/reports":
            await _send_reports(chat_id)
        else:
            await _send_appeals(chat_id)
        return

    await wbchat_api.send_message(
        chat_id, "Не знаю такой команды. /help — список."
    )


# --- нажатия кнопок ---


def _resolve_error_text(exc: HTTPException) -> str:
    detail = str(exc.detail or "")
    mapping = {
        "report not found": "Жалоба уже удалена",
        "already resolved": "Уже решено",
        "not a pin report": "Эта жалоба не на пин",
        "appeal not found": "Апелляция уже удалена",
        "unknown action": "Неизвестное действие",
    }
    return mapping.get(detail, "Действие не выполнено")


async def _on_callback(cq: dict) -> None:
    cq_id = str(cq.get("id") or "")
    if not cq_id:
        return
    msg = cq.get("message") or {}
    chat = msg.get("chat") or {}
    from_user = cq.get("from") or {}
    # В личном чате id чата совпадает с id человека — запасной путь, если
    # сервис прислал message без chat
    chat_id = int(chat.get("id") or from_user.get("id") or 0)
    if not chat_id:
        return
    user = wbchat.user_of_chat(chat_id)
    if not _is_admin(user):
        await wbchat_api.answer_callback_query(cq_id, "Нет доступа", show_alert=True)
        return

    data = str(cq.get("data") or "")
    msg_id = msg.get("message_id")

    if data == "adm:overview":
        await wbchat_api.answer_callback_query(cq_id)
        text, markup = _overview_payload()
        if msg_id:
            await wbchat_api.edit_message_text(chat_id, int(msg_id), text, markup)
        else:
            await wbchat_api.send_message(chat_id, text, markup)
        return

    if data in ("adm:reports", "adm:appeals"):
        await wbchat_api.answer_callback_query(cq_id)
        if data == "adm:reports":
            await _send_reports(chat_id)
        else:
            await _send_appeals(chat_id)
        return

    parts = data.split(":")
    if len(parts) == 4 and parts[0] == "adm" and parts[1] == "r":
        _, _, report_id, action = parts
        labels = {
            "hide_pin": "Пин скрыт",
            "dismiss": "Жалоба отклонена",
            "ban_user": "Пользователь забанен",
        }
        if action not in labels:
            await wbchat_api.answer_callback_query(cq_id, "Неизвестное действие", show_alert=True)
            return
        try:
            moderation.resolve_report(user["id"], report_id, action)
        except HTTPException as exc:
            await wbchat_api.answer_callback_query(
                cq_id, _resolve_error_text(exc), show_alert=True
            )
            return
        admin.record(user, f"report_{action}", "report", report_id, detail=action)
        label = labels[action]
        await wbchat_api.answer_callback_query(cq_id, label)
        if msg_id:
            original = str(msg.get("text") or "Жалоба")
            try:
                await wbchat_api.edit_message_text(
                    chat_id, int(msg_id), f"{original}\n\n✅ {label}", _kb([])
                )
            except wbchat_api.WbChatError as exc:
                # Сообщение могли удалить или оно слишком старое: вердикт уже
                # применён, карточку не обновить — не роняем обработку
                log.warning("wbchat: карточка жалобы не обновлена: %s", exc)
        return

    if len(parts) == 4 and parts[0] == "adm" and parts[1] == "a":
        _, _, appeal_id, action = parts
        labels = {"restore": "Пин восстановлен", "keep": "Скрытие оставлено"}
        if action not in labels:
            await wbchat_api.answer_callback_query(cq_id, "Неизвестное действие", show_alert=True)
            return
        try:
            moderation.resolve_appeal(user["id"], appeal_id, action)
        except HTTPException as exc:
            await wbchat_api.answer_callback_query(
                cq_id, _resolve_error_text(exc), show_alert=True
            )
            return
        admin.record(user, f"appeal_{action}", "appeal", appeal_id, detail=action)
        label = labels[action]
        await wbchat_api.answer_callback_query(cq_id, label)
        if msg_id:
            original = str(msg.get("text") or "Апелляция")
            try:
                await wbchat_api.edit_message_text(
                    chat_id, int(msg_id), f"{original}\n\n✅ {label}", _kb([])
                )
            except wbchat_api.WbChatError as exc:
                log.warning("wbchat: карточка апелляции не обновлена: %s", exc)
        return

    await wbchat_api.answer_callback_query(cq_id, "Неизвестное действие", show_alert=True)


async def handle_update(update: dict) -> None:
    """Обработать одно обновление getUpdates. Вынесено отдельно от цикла,
    чтобы тесты и вебхук могли звать его без сети."""
    if not wbchat.enabled() or not isinstance(update, dict):
        return
    msg = update.get("message")
    if isinstance(msg, dict):
        await _on_message(msg)
        return
    cq = update.get("callback_query")
    if isinstance(cq, dict):
        await _on_callback(cq)


# --- цикл опроса ---


def _error_text(exc: Exception) -> str:
    # WbChatError уже очищен от URL с токеном; чужие исключения — только тип
    if isinstance(exc, wbchat_api.WbChatError):
        return str(exc)
    return type(exc).__name__


async def run_loop() -> None:
    """Long polling до отмены задачи. Ошибка сети не убивает цикл: пауза и
    следующий запрос; offset сдвигается после обработки, подтверждая пачку."""
    if not wbchat.enabled():
        return
    offset: int | None = None
    log.info("WB Chat-бот запущен (long polling)")
    while True:
        try:
            updates = await wbchat_api.get_updates(offset, timeout=POLL_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("wbchat: опрос не удался: %s", _error_text(exc))
            await asyncio.sleep(ERROR_BACKOFF_S)
            continue
        for update in updates:
            try:
                await handle_update(update)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("wbchat: ошибка обработки обновления")
            uid = update.get("update_id") if isinstance(update, dict) else None
            if isinstance(uid, int):
                offset = uid + 1 if offset is None else max(offset, uid + 1)
