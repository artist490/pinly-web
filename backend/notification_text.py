# Текст уведомления по типу — один на все каналы доставки.
#
# Раньше он жил в push.py и был доступен только Expo-пушам. WB Chat-бот
# (backend/wbchat.py) показывает то же событие в чате, поэтому формулировки
# вынесены сюда: два канала не должны расходиться в словах и названии пина.
#
# По-русски, с именем автора, без родовых форм: род слова не знаем —
# «Аня сохранил ваш пин», «Новый комментарий» — не пишем, чтобы не угадывать.

import sqlite3


def message_text(
    conn: sqlite3.Connection, actor_id: str, ntype: str, pin_id: str | None
) -> str | None:
    """Текст уведомления или None, если тип не отправляется наружу."""
    actor = conn.execute(
        "select display_name from users where id = ?", (actor_id,)
    ).fetchone()
    name = (actor["display_name"] if actor else "") or "Кто-то"
    pin_title = ""
    if pin_id:
        row = conn.execute("select title from pins where id = ?", (pin_id,)).fetchone()
        if row:
            pin_title = row["title"] or ""
    quotes = f" «{pin_title[:40]}»" if pin_title else ""

    texts = {
        "pin_published": f"Ваш пин опубликован{quotes}",
        "pin_rejected": f"Пин отклонён модерацией{quotes}",
        "like": f"{name} нравится ваш пин{quotes}",
        "save": f"{name} сохранил ваш пин{quotes}",
        "comment": f"{name} прокомментировал ваш пин{quotes}",
        "reply": f"{name} ответил на ваш комментарий",
        "follow": f"{name} подписался на вас",
        "comment_like": f"{name} нравится ваш комментарий",
        "group_pin": f"{name} добавил пин в вашу группу",
        "group_poster": f"{name} разрешил вам публиковать в группу",
        "message": f"Новое сообщение от {name}",
        "want": f"{name} хочет повторить ваш пин{quotes}",
        "mention": f"{name} упомянул вас в комментарии",
        "board_post": f"{name} опубликовал новую подборку",
        "board_invite": f"{name} пригласил вас в соавторы доски",
    }
    return texts.get(ntype)
