# Личные уведомления: таблица notifications — лайки, реакции, сохранения в
# доску, подписки и комментарии на собственных пинах пользователя.
#
# Индивидуальность гарантируется сервером: список отдаётся только по сессии
# (me["id"]), чужие уведомления недоступны ни в каком виде. Свои действия
# уведомлений не создают; на внешние пины (не из таблицы pins) уведомлений
# нет — у них нет владельца-пользователя.
#
# Хуки notify_* вызывают маршруты (routers/likes, routers/boards,
# routers/social): сервисы друг о друге ничего не знают, а состав «действия,
# которые уведомляют» перечислен явно и без ленивых импортов-костылей.

import sqlite3
import time
import uuid

from . import live, pins, push, wbchat
from .db import connection
from .schemas import MAX_PIN_ID_LEN

MAX_KEEP = 200  # на пользователя, старые вытесняются при добавлении

# Типы, которыми человек может управлять на /settings. Список — контракт с
# фронтом: неизвестный тип не сохраняется, иначе в таблице копился бы мусор
# от опечаток.
PREF_TYPES = (
    "like",
    "save",
    "follow",
    "comment",
    "inspired",
    "useful",
    "reply",
    "comment_like",
    "group_pin",
    "group_poster",
    "want",
    "mention",
    "board_post",
    "board_invite",
    # системные итоги обработки своего пина (processing.py): актор — сам
    # владелец, текст не называет автора действия
    "pin_published",
    "pin_rejected",
    # еженедельное письмо «новое у ваших подписок» (backend/digest.py):
    # единственный тип, который уходит на почту, а не в приложение
    "digest",
)


def prefs_of(user_id: str) -> dict[str, bool]:
    """Все типы с текущим значением: отсутствие строки = включено."""
    with connection() as conn:
        rows = conn.execute(
            "select ntype, enabled from notification_prefs where user_id = ?",
            (user_id,),
        ).fetchall()
    stored = {r["ntype"]: bool(r["enabled"]) for r in rows}
    return {ntype: stored.get(ntype, True) for ntype in PREF_TYPES}


def set_prefs(user_id: str, prefs: dict[str, bool]) -> dict[str, bool]:
    """Сохранить только известные типы; остальные игнорируем."""
    with connection() as conn:
        for ntype, enabled in prefs.items():
            if ntype not in PREF_TYPES:
                continue
            conn.execute(
                "insert into notification_prefs (user_id, ntype, enabled) values (?, ?, ?) "
                "on conflict(user_id, ntype) do update set enabled = excluded.enabled",
                (user_id, ntype, 1 if enabled else 0),
            )
    return prefs_of(user_id)


def _wants(conn: sqlite3.Connection, user_id: str, ntype: str) -> bool:
    """Согласие на тип: строки нет — значит включено."""
    row = conn.execute(
        "select enabled from notification_prefs where user_id = ? and ntype = ?",
        (user_id, ntype),
    ).fetchone()
    return True if row is None else bool(row["enabled"])


def _notify(
    conn: sqlite3.Connection,
    recipient_id: str,
    actor_id: str,
    ntype: str,
    pin_id: str | None,
    ref_id: str | None = None,
) -> tuple[str, str, str, str | None] | None:
    """Положить уведомление: себе — никогда, непрочитанный дубликат того же
    события — не плодим (лайк-анлайк-лайк не спамит). Выключенный в настройках
    тип не создаётся вовсе.

    Возвращает данные для внешних каналов (push, WB Chat, SSE) — их зовёт
    _deliver ПОСЛЕ коммита транзакции: иначе запись задачи очереди в другое
    соединение упрётся в открытую транзакцию SQLite.
    """
    if recipient_id == actor_id or pin_id is not None and len(pin_id) > MAX_PIN_ID_LEN:
        return None
    if not _wants(conn, recipient_id, ntype):
        return None
    dup = conn.execute(
        "select 1 from notifications where user_id = ? and actor_id = ? and type = ? "
        "and ifnull(pin_id, '') = ifnull(?, '') and ifnull(ref_id, '') = ifnull(?, '') "
        "and read = 0",
        (recipient_id, actor_id, ntype, pin_id, ref_id),
    ).fetchone()
    if dup is not None:
        return None
    conn.execute(
        "insert into notifications (id, user_id, actor_id, type, pin_id, ref_id, created_at) "
        "values (?, ?, ?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), recipient_id, actor_id, ntype, pin_id, ref_id, time.time()),
    )
    conn.execute(
        "delete from notifications where user_id = ? and id not in "
        "(select id from notifications where user_id = ? order by created_at desc limit ?)",
        (recipient_id, recipient_id, MAX_KEEP),
    )
    return recipient_id, actor_id, ntype, pin_id


def _deliver(recipient_id: str, actor_id: str, ntype: str, pin_id: str | None) -> None:
    """Внешние каналы уведомления: пуш на телефон, WB Chat, живые вкладки.
    Вызывается после коммита уведомления в БД."""
    # пуш на телефон — задачей очереди (push.py): сеть и retry не в запросе
    push.notify_user(recipient_id, actor_id, ntype, pin_id)
    # WB Chat-бот — тем же путём, если чат привязан (wbchat.py)
    wbchat.notify_user(recipient_id, actor_id, ntype, pin_id)
    # Открытые вкладки получателя — сразу, не ждя тика опроса (см. live.py).
    # Сигнал без данных: клиент перечитает список и счётчик обычным GET,
    # поэтому формат уведомления здесь не дублируется.
    live.publish(recipient_id, "notifications")


def _notify_pin_owner(actor_id: str, pin_id: str, ntype: str) -> None:
    """Уведомить владельца пина; внешнего пина (нет строки в pins) нет адресата."""
    with connection() as conn:
        owner = pins.owner_id_of(conn, pin_id)
        if owner is None:
            return
        pending = _notify(conn, owner, actor_id, ntype, pin_id)
    if pending is not None:
        _deliver(*pending)


def notify_like(actor_id: str, pin_id: str) -> None:
    _notify_pin_owner(actor_id, pin_id, "like")


def notify_save(actor_id: str, pin_id: str) -> None:
    _notify_pin_owner(actor_id, pin_id, "save")


def notify_comment(actor_id: str, pin_id: str) -> None:
    _notify_pin_owner(actor_id, pin_id, "comment")


def notify_reaction(actor_id: str, pin_id: str, kind: str) -> None:
    """Тип уведомления совпадает с видом реакции: inspired или useful."""
    _notify_pin_owner(actor_id, pin_id, kind)


def notify_reply(actor_id: str, recipient_id: str, pin_id: str | None) -> None:
    """Ответ на комментарий уведомляет автора родительского комментария,
    а не владельца пина (тот уже получил notify_comment при его создании)."""
    if pin_id is None:
        return
    with connection() as conn:
        pending = _notify(conn, recipient_id, actor_id, "reply", pin_id)
    if pending is not None:
        _deliver(*pending)


def notify_comment_like(actor_id: str, comment_id: str) -> None:
    """Лайк комментария уведомляет автора комментария."""
    with connection() as conn:
        comment = conn.execute(
            "select user_id, pin_id from comments where id = ?", (comment_id,)
        ).fetchone()
        if comment is None:
            return
        pending = _notify(conn, comment["user_id"], actor_id, "comment_like", comment["pin_id"])
    if pending is not None:
        _deliver(*pending)


def notify_follow(actor_id: str, recipient_id: str) -> None:
    with connection() as conn:
        pending = _notify(conn, recipient_id, actor_id, "follow", None)
    if pending is not None:
        _deliver(*pending)


def notify_group_pin(actor_id: str, group_id: str, pin_id: str) -> None:
    """Пин в группе: уведомляем владельца группы, а не каждого участника —
    иначе активная группа спамила бы всех."""
    with connection() as conn:
        owner = conn.execute(
            "select owner_id from communities where id = ?", (group_id,)
        ).fetchone()
        if owner is None:
            return
        pending = _notify(conn, owner["owner_id"], actor_id, "group_pin", pin_id)
    if pending is not None:
        _deliver(*pending)


def _notify_system(recipient_id: str, ntype: str, pin_id: str) -> None:
    """Уведомление владельцу о его пине от самой системы: обычный _notify
    подавляет «себе», а здесь событие без чужого актора (публикация,
    отклонение цензурой) — получатель и адресат совпадают по смыслу.
    Настройки уведомлений уважаем так же, как в _notify."""
    if len(pin_id) > MAX_PIN_ID_LEN:
        return
    with connection() as conn:
        if not _wants(conn, recipient_id, ntype):
            return
        conn.execute(
            "insert into notifications (id, user_id, actor_id, type, pin_id, created_at) "
            "values (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), recipient_id, recipient_id, ntype, pin_id, time.time()),
        )
        conn.execute(
            "delete from notifications where user_id = ? and id not in "
            "(select id from notifications where user_id = ? order by created_at desc limit ?)",
            (recipient_id, recipient_id, MAX_KEEP),
        )
    _deliver(recipient_id, recipient_id, ntype, pin_id)


def notify_pin_published(pin_id: str) -> None:
    with connection() as conn:
        owner = pins.owner_id_of(conn, pin_id)
    if owner is not None:
        _notify_system(owner, "pin_published", pin_id)


def notify_pin_rejected(pin_id: str) -> None:
    with connection() as conn:
        owner = pins.owner_id_of(conn, pin_id)
    if owner is not None:
        _notify_system(owner, "pin_rejected", pin_id)


def notify_group_poster(owner_id: str, recipient_id: str) -> None:
    """Владелец выдал право публикации; pin_id нет — событие про группу."""
    with connection() as conn:
        pending = _notify(conn, recipient_id, owner_id, "group_poster", None)
    if pending is not None:
        _deliver(*pending)


def notify_mention(actor_id: str, recipient_id: str, pin_id: str) -> None:
    """Упомянули @имя в комментарии к пину."""
    with connection() as conn:
        pending = _notify(conn, recipient_id, actor_id, "mention", pin_id)
    if pending is not None:
        _deliver(*pending)


def notify_board_post(actor_id: str, recipient_id: str, board_id: str) -> None:
    """Автор опубликовал подборку из доски."""
    with connection() as conn:
        pending = _notify(conn, recipient_id, actor_id, "board_post", None, board_id)
    if pending is not None:
        _deliver(*pending)


def notify_board_invite(actor_id: str, recipient_id: str, board_id: str) -> None:
    """Владелец пригласил в соавторы доски."""
    with connection() as conn:
        pending = _notify(conn, recipient_id, actor_id, "board_invite", None, board_id)
    if pending is not None:
        _deliver(*pending)


def notification_json(conn: sqlite3.Connection, r: sqlite3.Row) -> dict:
    actor = conn.execute(
        "select display_name, avatar_url from users where id = ?", (r["actor_id"],)
    ).fetchone()
    pin_row = (
        conn.execute("select title from pins where id = ?", (r["pin_id"],)).fetchone()
        if r["pin_id"]
        else None
    )
    ref_id = r["ref_id"] if "ref_id" in r.keys() else None
    board_row = (
        conn.execute("select title from boards where id = ?", (ref_id,)).fetchone()
        if ref_id
        else None
    )
    return {
        "id": r["id"],
        "type": r["type"],
        "createdAt": int(r["created_at"] * 1000),
        "read": bool(r["read"]),
        "actor": {
            "id": r["actor_id"],
            "name": (actor["display_name"] if actor else None) or "Пользователь",
            "avatarUrl": actor["avatar_url"] if actor else None,
        },
        "pin": (
            {"id": r["pin_id"], "title": (pin_row["title"] if pin_row else None)}
            if r["pin_id"]
            else None
        ),
        "board": (
            {"id": ref_id, "title": board_row["title"] if board_row else None}
            if ref_id and board_row is not None
            else None
        ),
    }


def list_items(me_id: str) -> dict:
    """Только свои уведомления: чужие по id не читаются никогда."""
    with connection() as conn:
        rows = conn.execute(
            "select * from notifications where user_id = ? order by created_at desc limit 100",
            (me_id,),
        ).fetchall()
        return {
            "items": [notification_json(conn, r) for r in rows],
            "unread": unread_count_of(conn, me_id),
        }


def unread_count(me_id: str) -> int:
    """Лёгкий счётчик для бейджа колокольчика."""
    with connection() as conn:
        return unread_count_of(conn, me_id)


def unread_count_of(conn: sqlite3.Connection, me_id: str) -> int:
    return conn.execute(
        "select count(*) as c from notifications where user_id = ? and read = 0", (me_id,)
    ).fetchone()["c"]


def mark_all_read(me_id: str) -> None:
    with connection() as conn:
        conn.execute("update notifications set read = 1 where user_id = ? and read = 0", (me_id,))


# --- чистка (вызывается из erasure.py) ---


def remove_pin_rows(conn: sqlite3.Connection, pin_id: str) -> None:
    """Уведомления о лайках/сохранениях/комментариях мёртвого пина не нужны."""
    conn.execute("delete from notifications where pin_id = ?", (pin_id,))
