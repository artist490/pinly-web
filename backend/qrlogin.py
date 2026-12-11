# Вход по QR-коду: одно устройство показывает код, другое подтверждает вход.
#
# Поток как в Telegram Web:
#   1. Компьютер просит токен (POST /api/auth/qr/start) и рисует QR.
#   2. Телефон, уже вошедший в аккаунт, открывает /qr/<token> и подтверждает.
#   3. Компьютер забирает подтверждение (POST /api/auth/qr/<token>/claim) и
#      получает свою сессионную куку — пароль на нём не вводится вовсе.
#
# Токен — единственный секрет во всей схеме: 32 байта из secrets, живёт три
# минуты и срабатывает один раз. Подделать чужой QR бессмысленно: он создаёт
# заявку, которую подтвердить может только владелец аккаунта на телефоне, а
# без подтверждения claim не отдаёт ничего.
#
# Адрес для телефона считает сервер, но исходный origin берёт у клиента:
# за Next-прокси запрос приходит с Host=127.0.0.1:8000, и настоящий порт сайта
# из него не восстановить. Клиентский origin не является доверием — он влияет
# только на картинку, которую человек показывает сам себе.
#
# Чистка старых строк идёт при каждом start(): отдельного планировщика в
# проекте нет, а таблица иначе росла бы вечно.

import os
import re
import secrets
import socket
import time
from urllib.parse import urlsplit

from fastapi import Request

from .db import connection
from .session import is_https

# Сколько живёт код. Три минуты — столько человек реально тратит на «достать
# телефон и навести камеру», и при этом украденный скриншот кода успевает
# протухнуть.
TTL_S = 180.0

# Старые строки держим час после истечения: короткий хвост нужен, чтобы
# опоздавший claim получил внятное «истёк», а не «неизвестный токен».
RETAIN_S = 3600.0

LOCAL_NAMES = ("", "localhost", "127.0.0.1", "::1", "[::1]")


def origin_allowed(origin: str) -> bool:
    """Разрешён ли origin, который прислал браузер.

    Без PINLY_PUBLIC_URL ограничений нет: адрес сайта может быть каким
    угодно (localhost, LAN, ещё не названный домен) — фишинг тогда ловит
    не allowlist, а экран подтверждения, где человек видит настоящий адрес.
    Задан — принимаем только его: страница на постороннем домене не сможет
    даже получить валидный QR со своим адресом.

    Исключение — тот же сайт по адресу в локальной сети: когда задан localhost,
    public_base_url и так зашивает в QR сетевой IP этой машины, и страница,
    открытая сразу по нему, — это тот же сайт на стенде, а не посторонний.
    """
    allowed = (os.environ.get("PINLY_PUBLIC_URL") or os.environ.get("NEXT_PUBLIC_SITE_URL") or "").strip().rstrip("/")
    if not allowed:
        return True
    try:
        allowed_url = urlsplit(allowed)
        allowed_host = allowed_url.netloc.lower()
        got_host = urlsplit(origin.strip()).netloc.lower()
    except ValueError:
        return False
    if not got_host:
        return False
    if got_host == allowed_host:
        return True
    ip = lan_ip() if allowed_url.hostname in LOCAL_NAMES else None
    if not ip:
        return False
    lan_host = f"{ip}:{allowed_url.port}" if allowed_url.port else ip
    return got_host == lan_host


def start(base_url: str, user_agent: str = "", ip: str = "") -> dict:
    """Создать заявку на вход. Возвращает токен, срок жизни и адрес для QR.

    User-Agent и IP сохраняем, чтобы телефон показал, чей браузер просит вход:
    это единственное, что отличает настоящий QR от подсунутого на фишинговой
    странице.
    """
    token = secrets.token_urlsafe(32)
    approve = f"{base_url.rstrip('/')}/qr/{token}"
    now = time.time()
    with connection() as conn:
        conn.execute("delete from qr_logins where expires_at < ?", (now - RETAIN_S,))
        conn.execute(
            "insert into qr_logins (token, approve_url, user_agent, ip, created_at, expires_at) "
            "values (?, ?, ?, ?, ?, ?)",
            (token, approve, user_agent[:400], ip[:64], now, now + TTL_S),
        )
    return {"token": token, "expiresIn": int(TTL_S), "approveUrl": approve}


_BROWSERS = (
    (re.compile(r"Edg/"), "Edge"),
    (re.compile(r"OPR/|Opera"), "Opera"),
    (re.compile(r"YaBrowser/"), "Яндекс.Браузер"),
    (re.compile(r"Firefox/"), "Firefox"),
    (re.compile(r"Chrome/"), "Chrome"),
    (re.compile(r"Safari/"), "Safari"),
)
_SYSTEMS = (
    (re.compile(r"Windows NT"), "Windows"),
    (re.compile(r"Android"), "Android"),
    (re.compile(r"iPhone|iPad|iPod"), "iOS"),
    (re.compile(r"Mac OS X"), "macOS"),
    (re.compile(r"Linux"), "Linux"),
)


def describe_client(user_agent: str) -> str:
    """Человеческая подпись браузера и ОС. Без UA — «неизвестное устройство»."""
    ua = user_agent or ""
    browser = next((name for pattern, name in _BROWSERS if pattern.search(ua)), "")
    system = next((name for pattern, name in _SYSTEMS if pattern.search(ua)), "")
    parts = [p for p in (browser, system) if p]
    return " · ".join(parts) if parts else "неизвестное устройство"


def context(token: str) -> dict | None:
    """Данные запроса для экрана подтверждения (только для вошедшего)."""
    with connection() as conn:
        row = conn.execute(
            "select approve_url, user_agent, ip, created_at from qr_logins where token = ?",
            (token,),
        ).fetchone()
    if row is None:
        return None
    return {
        "host": urlsplit(row["approve_url"] or "").netloc,
        "device": describe_client(row["user_agent"] or ""),
        "ip": row["ip"] or "",
        "createdAt": int(float(row["created_at"]) * 1000),
    }


def approve_url(token: str) -> str | None:
    """Адрес, зашитый в QR: картинку отдаёт отдельный GET без тела запроса."""
    with connection() as conn:
        row = conn.execute(
            "select approve_url from qr_logins where token = ?", (token,)
        ).fetchone()
    return row["approve_url"] if row else None


def status(token: str) -> str:
    """Состояние заявки: pending, approved, claimed, expired или unknown.

    Отдельный claimed (а не просто expired) нужен интерфейсу: «код уже
    использован» и «код устарел» — разные сообщения, и второе предлагает
    показать новый код, а первое нет.
    """
    now = time.time()
    with connection() as conn:
        row = conn.execute(
            "select expires_at, approved_at, claimed_at from qr_logins where token = ?",
            (token,),
        ).fetchone()
    if row is None:
        return "unknown"
    if row["claimed_at"] is not None:
        return "claimed"
    if row["expires_at"] < now:
        return "expired"
    if row["approved_at"] is not None:
        return "approved"
    return "pending"


def approve(token: str, user_id: str) -> None:
    """Подтвердить вход от имени вошедшего пользователя.

    Повторное подтверждение уже подтверждённой заявки разрешено: телефон мог
    отправить запрос дважды (двойной тап), и второй не должен ломать первый.
    А вот подтверждать заявку после того, как её уже забрали, нельзя.
    """
    now = time.time()
    with connection() as conn:
        row = conn.execute(
            "select expires_at, claimed_at from qr_logins where token = ?", (token,)
        ).fetchone()
        if row is None:
            raise ValueError("unknown")
        if row["claimed_at"] is not None:
            raise ValueError("claimed")
        if row["expires_at"] < now:
            raise ValueError("expired")
        conn.execute(
            "update qr_logins set user_id = ?, approved_at = ? where token = ?",
            (user_id, now, token),
        )


def claim(token: str) -> str | None:
    """Забрать подтверждение: вернуть user_id или None.

    Одноразовость обеспечивает условие в самом update, а не проверка перед ним:
    два одновременных claim от одного токена не должны оба получить сессию.
    """
    now = time.time()
    with connection() as conn:
        row = conn.execute(
            "select user_id, expires_at, approved_at from qr_logins where token = ?",
            (token,),
        ).fetchone()
        if row is None or row["approved_at"] is None or row["expires_at"] < now:
            return None
        changed = conn.execute(
            "update qr_logins set claimed_at = ? where token = ? and claimed_at is null",
            (now, token),
        )
        if changed.rowcount != 1:
            return None
    return row["user_id"]


# --- адрес, который попадёт в QR ---


def lan_ip() -> str | None:
    """Адрес этой машины в локальной сети.

    UDP-сокет к внешнему адресу не отправляет ни одного пакета: connect только
    выбирает маршрут и заполняет локальный адрес. Так мы получаем именно тот
    интерфейс, через который машина видна соседям по сети, не перебирая
    список адаптеров (там бывают и виртуальные, и отключённые).
    """
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        return None


def public_base_url(request: Request, origin: str = "") -> str:
    """Адрес сайта, доступный с телефона.

    QR, нарисованный на компьютере, почти всегда открывают по localhost — и
    телефон по такому адресу придёт в никуда. Поэтому localhost подменяем на
    адрес в локальной сети: код должен работать сразу, без настройки.
    """
    parsed = urlsplit(origin.strip()) if origin else None
    if parsed is not None and parsed.scheme in ("http", "https") and parsed.netloc:
        if parsed.hostname in LOCAL_NAMES:
            ip = lan_ip()
            if ip:
                port = f":{parsed.port}" if parsed.port else ""
                return f"{parsed.scheme}://{ip}{port}"
        return f"{parsed.scheme}://{parsed.netloc}"

    # Запасной путь — заголовки запроса. Работает, если прокси сохраняет
    # исходный Host; при проксировании на 127.0.0.1:8000 сюда попадает он.
    host = request.headers.get("host", "")
    scheme = "https" if is_https(request) else "http"
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if name in LOCAL_NAMES:
        ip = lan_ip()
        if ip:
            port = host.rsplit(":", 1)[1] if host.count(":") == 1 else "3000"
            return f"{scheme}://{ip}:{port}"
    return f"{scheme}://{host}" if host else "http://localhost:3000"


def qr_svg(data: str) -> str:
    """QR-код как самодостаточный SVG.

    Рисуем сами, а не через segno.svg_inline: тот отдаёт `<path class="qrline">`
    со ссылкой на CSS-класс, но без самого `<style>` и без stroke-width. В
    браузере такой SVG показывает белый квадрат с еле заметными волосками —
    код не читается камерой. Здесь только заливка: горизонтальные полосы
    тёмных модулей одной строки слиты в один прямоугольник, поэтому файл
    остаётся компактным и не зависит ни от шрифтов, ни от стилей.
    """
    import segno

    qr = segno.make(data, error="m")
    matrix = qr.matrix
    size = len(matrix)
    border = 2
    total = size + border * 2

    parts: list[str] = []
    for y, row in enumerate(matrix):
        x = 0
        while x < size:
            if row[x]:
                run = 1
                while x + run < size and row[x + run]:
                    run += 1
                parts.append(f"M{x + border} {y + border}h{run}v1h-{run}z")
                x += run
            else:
                x += 1

    path = "".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges" role="img">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{path}" fill="#0e0f11"/>'
        f"</svg>"
    )
