# Еженедельный дайджест на почту (план расширения, B2).
#
# Канал возврата без установленного приложения: «новое у ваших подписок»
# раз в неделю. Отправляет владелец или планировщик: POST /api/admin/digest
# (routers/moderation.py) — по сессии владельца или по секрету
# PINLY_DIGEST_TOKEN в заголовке Authorization: Bearer.
#
# Адреса получателей и их письма — персональные данные: в лог попадает
# только счёт, не список.

import logging
import time
from html import escape

from . import mail
from .db import connection

log = logging.getLogger("pinly.digest")

# внешние ссылки в письме: тот же адрес, что у писем подтверждения —
# PINLY_PUBLIC_URL, затем NEXT_PUBLIC_SITE_URL. Раньше здесь читался только
# первый, и прод по README рассылал ссылки на localhost.
def public_url() -> str:
    return mail.public_url()


def _subscribers(conn) -> list[dict]:
    """Кому письмо: подписки есть, тип включён, письмо пришло хоть раз и не
    отписан. Отписка — тот же notification_prefs (ntype='digest'), что и в
    настройках приложения."""
    rows = conn.execute(
        "select u.id, u.email, u.display_name from users u "
        "where u.is_blocked = 0 and exists (select 1 from follows f where f.follower_id = u.id) "
        "and not exists (select 1 from notification_prefs p where p.user_id = u.id "
        "and p.ntype = 'digest' and p.enabled = 0)",
    ).fetchall()
    return [dict(r) for r in rows]


def collect(days: int = 7, per_user_limit: int = 3) -> list[dict]:
    """Сводка рассылки: кому и какие пины. Без отправки — её вызывает тест."""
    since = time.time() - days * 86400
    base = public_url()
    out: list[dict] = []
    with connection() as conn:
        for user in _subscribers(conn):
            rows = conn.execute(
                "select p.id, p.title, a.display_name as author from pins p "
                "join follows f on f.followee_id = p.user_id "
                "join users a on a.id = p.user_id "
                "where f.follower_id = ? and p.created_at > ? "
                "and (p.is_hidden = 0 or p.is_hidden is null) "
                "order by p.created_at desc limit ?",
                (user["id"], since, per_user_limit),
            ).fetchall()
            if not rows:
                continue
            out.append(
                {
                    "userId": user["id"],
                    "email": user["email"],
                    "name": user["display_name"] or "читатель",
                    "pins": [
                        {
                            "title": r["title"] or "Без названия",
                            "author": r["author"] or "Пользователь",
                            "url": f"{base}/pin/{r['id']}",
                        }
                        for r in rows
                    ],
                }
            )
    return out


def _html(items: list[dict], days: int) -> tuple[str, str]:
    """Простое письмо: заголовок, список пинов ссылками. Без картинок —
    попадание в спам и клики важнее красоты."""
    host = public_url()
    # title и author — пользовательские данные, и письмо уходит всем
    # подписчикам: без escape тайтл вида «</a><img onerror=…» исполнялся
    # бы в ящике каждого. url собран из id из БД, там экранировать нечего.
    li = "".join(
        f'<li><a href="{p["url"]}">{escape(p["title"])}</a> — {escape(p["author"])}</li>'
        for p in items
    )
    html = (
        f"<p>Новое у ваших подписок за {days} дней:</p>"
        f"<ul>{li}</ul>"
        f'<p><a href="{host}">Pinly</a></p>'
    )
    text = "\n".join(f'{p["title"]} — {p["author"]}: {p["url"]}' for p in items)
    return html, text


def send_digest(days: int = 7) -> dict:
    """Отправить все письма. Возвращает сводку: sent / skipped / failed."""
    if mail.transport() != "brevo":
        log.warning("дайджест не отправлен: транспорт %s (нужен brevo)", mail.transport())
        return {"sent": 0, "skipped": 0, "failed": 0, "reason": f"transport={mail.transport()}"}
    subscribers = collect(days)
    sent = failed = 0
    for item in subscribers:
        html, text = _html(item["pins"], days)
        ok = mail._deliver(
            item["email"],
            "Новое у ваших подписок — Pinly",
            html,
            text,
        )
        if ok:
            sent += 1
        else:
            failed += 1
    log.info("дайджест: отправлено %s, не удалось %s", sent, failed)
    return {"sent": sent, "skipped": 0, "failed": failed}
