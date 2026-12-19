# Челлендж недели: тема детерминированно выбирается по ISO-неделе из
# статического списка тегов. Окно — понедельник 00:00 UTC текущей недели
# плюс 7 дней; участники — уникальные авторы подходящих пинов.

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from . import pins
from .db import connection

CHALLENGES: tuple[dict, ...] = (
    (
        "еда",
        "Неделя вкусов",
        "Готовим и снимаем любимые блюда: покажите, что у вас на столе.",
    ),
    (
        "десерт",
        "Сладкая неделя",
        "Десерты, торты и пирожные — всё, что радует сладкоежек.",
    ),
    (
        "выпечка",
        "Тёплая выпечка",
        "Хлеб, булочки и пироги: аромат из духовки на ваших кадрах.",
    ),
    (
        "фрукты",
        "Сочные фрукты",
        "Фруктовые натюрморты, смузи и летние краски в кадре.",
    ),
    (
        "ягоды",
        "Ягодный сезон",
        "Свежие ягоды и десерты с ними — поделитесь ягодным настроением.",
    ),
    (
        "декор",
        "Декор и детали",
        "Уютные детали интерьера и ручные украшения для дома.",
    ),
    (
        "интерьер",
        "Мой интерьер",
        "Покажите пространство, в котором живёте и творите.",
    ),
    (
        "природа",
        "Природа рядом",
        "Пейзажи, растения и всё живое вокруг нас.",
    ),
    (
        "путешествия",
        "В дорогу",
        "Маршруты, города и впечатления из поездок.",
    ),
    (
        "мода",
        "Стиль недели",
        "Образы, аксессуары и модные сочетания сезона.",
    ),
    (
        "искусство",
        "Искусство вокруг",
        "Иллюстрации, картины и творческие эксперименты.",
    ),
)


def current(now: datetime | None = None) -> dict:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    today = moment.astimezone(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    start = datetime(monday.year, monday.month, monday.day, tzinfo=timezone.utc)
    end = start + timedelta(days=7)
    iso = monday.isocalendar()
    tag, title, description = CHALLENGES[(iso[0] * 53 + iso[1]) % len(CHALLENGES)]
    start_ts = start.timestamp()
    wanted = tag.lower()
    with connection() as conn:
        rows = conn.execute(
            f"select * from pins where {pins.visible_clause()} and created_at >= ? "
            "order by coalesce(published_at, created_at) desc",
            (start_ts,),
        ).fetchall()
        matched = []
        for row in rows:
            try:
                tags = json.loads(row["tags"] or "[]")
            except (ValueError, TypeError):
                tags = []
            if any(str(t).lower() == wanted for t in tags):
                matched.append(row)
            if len(matched) >= 12:
                break
        cards = pins.cards(conn, matched)
    participants = len({card["userId"] for card in cards if card.get("userId")})
    return {
        "challenge": {
            "tag": tag,
            "title": title,
            "description": description,
            "startsAt": int(start_ts * 1000),
            "endsAt": int(end.timestamp() * 1000),
            "participants": participants,
            "pins": cards,
        }
    }
