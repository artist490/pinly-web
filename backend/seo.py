# Список URL для поисковой карты (sitemap.ts).
#
# Node-слой не имеет доступа к SQLite бэкенда, а карте нужны реальные
# адреса: пины пользователей, открытые доски, профили. Без этого эндпоинта
# sitemap остаётся списком мок-пинов из src/data/pins.ts, то есть описанием
# витрины, а не сайта.
#
# В ответе только пути и даты: ни названий досок, ни имён авторов, ни email —
# файл публичный и читается кем угодно.

from datetime import date

from fastapi import HTTPException

from .db import connection

# Google принимает до 50 000 адресов в карте; столько здесь нет и не будет
# долго, но потолок нужен, чтобы один запрос не вытаскивал всю базу.
MAX_URLS = 5000
RATE_LIMIT = 30
RATE_WINDOW_S = 3600.0

# Секретные доски исключены тем же условием, что в social.user_boards: для
# чужих их не существует, и в карте их быть не должно.
QUERIES = {
    # пин, скрытый модерацией, из публичной карты исчезает: страница отдаёт 404
    "pins": (
        "select id, created_at from pins where status = 'published' and (is_hidden = 0 or is_hidden is null) "
        "order by created_at desc",
        "/pin/",
    ),
    # Пустые доски не нужны краулеру: публичная страница без пинов — это
    # страница без обложки и с низкой ценностью для индекса. Доска с любым
    # сохранённым пином (включая внешний снапшот) уже витрина.
    "boards": (
        "select b.id, b.created_at from boards b "
        "where (b.is_secret = 0 or b.is_secret is null) "
        "and exists (select 1 from board_pins bp where bp.board_id = b.id) "
        "order by b.created_at desc",
        "/board/",
    ),
    # Профиль без опубликованных и видимых пинов индексировать нечего:
    # пустая витрина только раздувает карту. Заблокированные тоже мимо.
    "users": (
        "select u.id, u.created_at from users u "
        "where u.is_blocked = 0 "
        "and exists (select 1 from pins p where p.user_id = u.id "
        "and p.status = 'published' and (p.is_hidden = 0 or p.is_hidden is null)) "
        "order by u.created_at desc",
        "/profile/",
    ),
    # страницы тегов: имя тега становится последним сегментом пути; фронт
    # энкодит его в sitemap.ts сам (теги бывают кириллические). Группировка
    # по сырому значению: SQL-ный lower() не знает кириллицу. Скрытые и
    # отклонённые пины не должны тянуть свои теги в индекс.
    "tags": (
        "select t.value as id, max(p.created_at) as created_at "
        "from pins p join json_each(p.tags) t "
        "where p.status = 'published' and (p.is_hidden = 0 or p.is_hidden is null) "
        "group by t.value order by created_at desc",
        "/tag/",
    ),
    # группы: скрытые модерацией в карту не попадают — как секретные доски
    "groups": (
        "select id, created_at from communities where (is_hidden = 0 or is_hidden is null) "
        "order by created_at desc",
        "/group/",
    ),
}

KINDS = tuple(QUERIES)


def check_kind(kind: str) -> None:
    if kind != "all" and kind not in QUERIES:
        raise HTTPException(400, "unknown kind")


def cap_limit(limit: int) -> int:
    """Завышенный лимит режется на стороне сервера, а не клиента."""
    return max(1, min(int(limit or MAX_URLS), MAX_URLS))


def day(ts: float) -> str:
    try:
        return date.fromtimestamp(ts).isoformat()
    except (OverflowError, OSError, ValueError):
        return date.today().isoformat()


def urls(kind: str, limit: int) -> list[dict]:
    names = KINDS if kind == "all" else (kind,)
    result: list[dict] = []
    with connection() as conn:
        for name in names:
            sql, prefix = QUERIES[name]
            for row in conn.execute(sql + " limit ?", (limit,)).fetchall():
                result.append({"path": f"{prefix}{row['id']}", "lastmod": day(row["created_at"])})
    return result
