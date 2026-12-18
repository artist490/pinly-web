# -*- coding: utf-8 -*-
"""Подготовка текста и ссылок к локальной модерации.

Ссылки извлекаются из заголовка/описания/комментария (со схемой, `www.` и
голые домены с распространёнными зонами). Перед классификатором фишинга URL
нормализуется: схема по умолчанию, хост в punycode — без этого ruCLIP-подобный
URL-токенизатор не видит кириллические домены (`сбербанк-онлайн.рф` после
`idna` превращается в `xn----...` и ловится моделью, а сырой кириллический
вариант пропускался с вероятностью ~0.10).
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse

# URL со схемой и с www. — основа; голые домены ловим отдельно, чтобы
# «сбербанк-онлайн.рф/войти» из текста тоже попал в проверку.
_SCHEME_URL = re.compile(r"""(?i)\bhttps?://[^\s<>"'«»()\[\]{}]+""")
_WWW_URL = re.compile(r"""(?i)(?<![\w@.-])www\.[^\s<>"'«»()\[\]{}]+""")
_BARE_TLD = (
    r"ru|su|by|kz|ua|com|net|org|info|biz|pro|site|online|shop|club|top|xyz|"
    r"cc|me|tv|app|dev|link|click|live|store|icu|vip|рф"
)
_BARE_DOMAIN = re.compile(
    rf"""(?i)(?<![\w@.-])(?:[a-z0-9а-яё](?:[a-z0-9а-яё-]{{0,61}}[a-z0-9а-яё])?\.)+"""
    rf"""(?:{_BARE_TLD})(?![\w-])(?:/[^\s<>"'«»()\[\]{{}}]*)?"""
)

_TRAILING = ".,;:!?)»\"'"

# Слово «пин» и его формы в русских токсичных датасетах — сленговое
# сокращение оскорбления, поэтому rubert-tiny-toxicity видит угрозу/оскорбление
# в безобидном «Скрываемый пин» (toxic ~0.9). Для Pinly это доменное слово:
# подменяем его нейтральным «изображение» перед классификатором токсичности.
# Смысл оскорбления в остальных словах («ёбаный пин», «пин, иди нахуй»)
# сохраняется — проверено на примерах.
_PIN_TERM = re.compile(
    r"(?i)(?<![\w-])пин(?:а|у|ом|е|ы|ов|ам|ами|ах|борд[а-яё]*)?(?![\w-])"
)

# Максимум ссылок, которые отдаём классификатору за один проход: остальные
# в реальном пине/комментарии — уже очевидный спам, а инференс не бесплатный
# по времени.
MAX_URLS = 8


def _clean(token: str) -> str:
    """Снять хвостовую пунктуацию/закрывающие скобки с найденной ссылки."""
    while token and token[-1] in _TRAILING:
        token = token[:-1]
    return token


def extract_urls(text: str | None, extra: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Ссылки из текста + явно переданные (например, source_url пина).

    Возвращает исходные строки в порядке появления, без дублей; сам URL не
    переписываем — нормализацию делает classifier (чтобы в detail остался
    исходный адрес для человека).
    """
    found: list[tuple[int, str]] = []
    source = text or ""
    spans: list[tuple[int, int]] = []

    for pattern in (_SCHEME_URL, _WWW_URL):
        for match in pattern.finditer(source):
            if any(start <= match.start() < end for start, end in spans):
                continue
            url = _clean(match.group(0))
            if url:
                found.append((match.start(), url))
                spans.append((match.start(), match.end()))

    for match in _BARE_DOMAIN.finditer(source):
        if any(start <= match.start() < end for start, end in spans):
            continue
        url = _clean(match.group(0))
        if url:
            found.append((match.start(), url))
            spans.append((match.start(), match.end()))

    found.sort(key=lambda item: item[0])
    ordered: list[str] = []
    seen: set[str] = set()
    for _pos, url in found:
        if url not in seen:
            seen.add(url)
            ordered.append(url)
    for raw in extra or ():
        url = (raw or "").strip()
        if url and url not in seen:
            seen.add(url)
            ordered.append(url)
    return ordered[:MAX_URLS]


def normalize_url(url: str) -> str:
    """URL → каноническая строка для классификатора фишинга.

    Хост в punycode (IDNA), схема по умолчанию `http`, хост в нижнем регистре.
    Битый URL возвращаем как есть — классификатор всё равно получит строку.
    """
    raw = (url or "").strip()
    if not raw:
        return raw
    if not re.match(r"^[a-z][a-z0-9+.-]*://", raw, re.I):
        raw = "http://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
        host = parts.hostname or ""
        if host and any(ord(ch) > 127 for ch in host):
            try:
                host = host.encode("idna").decode("ascii")
            except UnicodeError:
                pass
        host = host.lower()
        netloc = host
        if parts.port:
            netloc = f"{host}:{parts.port}"
        return urllib.parse.urlunsplit(
            (parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment)
        )
    except ValueError:
        return raw


def url_host(url: str) -> str:
    """Хост ссылки (для короткого человекочитаемого summary)."""
    try:
        parts = urllib.parse.urlsplit(url if "://" in url else f"http://{url}")
        return parts.hostname or url
    except ValueError:
        return url


def mask_domain_terms(text: str) -> str:
    """Заменить доменные «пин/пины/пинборд» нейтральным словом.

    Только для классификатора токсичности: в его обучающих данных «пин» —
    сленговое оскорбление, и без маски любой заголовок про пин получал бы
    toxic ~0.9. Ссылки и оригинальный текст не меняются.
    """
    return _PIN_TERM.sub("изображение", text)


# ── фишинг-ссылки: доверенные хосты и структурные признаки ──────────────
#
# URL-модель обучена на англоязычных датасетах и сама по себе ошибается:
# помечает легитимные dzen.ru, disk.yandex.ru, i.pinimg.com, youtu.be и
# даже сбербанк.рф (в punycode), зато пропускает часть русских фишинговых
# доменов. Поэтому решение принимается только когда совпали и модель, и
# структурный признак подозрительности; заведомо известные площадки не
# гоняем через модель вовсе.

TRUSTED_HOSTS = (
    # площадки и сервисы, на которых пользователи делятся контентом
    "yandex.ru", "yandex.com", "ya.ru", "yandex.net", "dzen.ru", "vk.com",
    "vk-cdn.net", "userapi.com", "ok.ru", "mail.ru", "tass.ru", "ria.ru",
    "rbc.ru", "t.me", "telegram.me", "telegram.org", "youtube.com", "youtu.be",
    "googlevideo.com", "google.com", "googleusercontent.com", "goo.gl",
    "gstatic.com", "github.com", "githubusercontent.com", "wikipedia.org",
    "wikimedia.org", "flickr.com", "staticflickr.com", "pinimg.com",
    "pinterest.com", "pinterest.ru", "imgur.com", "i.imgur.com", "avito.ru",
    "ozon.ru", "wildberries.ru", "market.yandex.ru", "aliexpress.ru",
    "lamoda.ru", "instagram.com", "facebook.com", "rutube.ru", "2gis.ru",
    "habr.com", "vc.ru", "stackoverflow.com", "unsplash.com", "pexels.com",
    "pixabay.com", "sberbank.ru", "sberbank.com", "gosuslugi.ru",
    # официальные кириллические домены (сравниваем и после IDNA-декодирования)
    "сбербанк.рф", "госуслуги.рф",
)

# Токены брендов, которые фишеры дописывают к своим доменам
# («sberbank-online24.ru», «ozon-vyigrysh.ru»).
BRAND_TOKENS = frozenset(
    (
        "sberbank", "sber", "сбербанк", "сбер", "gosuslugi", "госуслуги", "ozon",
        "озон", "wildberries", "вайлдберриз", "avito", "авито", "paypal",
        "tinkoff", "тинькофф", "tbank", "тбанк", "vtb", "втб", "alfa", "альфа",
        "mail", "yandex", "яндекс", "google", "apple", "microsoft", "telegram",
        "whatsapp", "instagram", "facebook", "steam", "netflix", "youtube",
        "ютуб", "rutube", "рутуб", "vk", "вк",
    )
)

SHORTENER_HOSTS = frozenset(
    (
        "bit.ly", "tinyurl.com", "t.co", "clck.ru", "vk.cc", "ow.ly", "is.gd",
        "cutt.ly", "rebrand.ly", "goo.su", "u.to", "qps.ru", "clc.to",
        "shorturl.at", "s.id", "v.gd",
    )
)

RISKY_TLDS = frozenset(
    (
        "xyz", "top", "icu", "click", "link", "live", "club", "site", "online",
        "shop", "store", "vip", "work", "buzz", "sbs", "cfd", "monster",
        "rest", "cam", "surf", "fit", "life",
    )
)

_PATH_KEYWORDS = re.compile(
    r"(?i)(?:login|signin|sign-in|verify|confirm|secure|account|password|"
    r"wallet|bonus|prize|priz|promo|podarok|vyigrysh|"
    r"войти|вход|подтверд|оплат|бонус|подар|выигрыш|промокод|обман|приз)"
)


def _decoded_host(host: str) -> str:
    """Хост в нижнем регистре; punycode → Unicode, если получается."""
    host = (host or "").lower().strip(".")
    if "xn--" in host:
        try:
            return host.encode("ascii").decode("idna").lower()
        except (UnicodeError, ValueError):
            return host
    return host


def host_of(url: str) -> str:
    """Хост URL (для проверок; без схемы добавляем http://)."""
    try:
        parts = urllib.parse.urlsplit(url if "://" in url else f"http://{url}")
        return (parts.hostname or "").lower().strip(".")
    except ValueError:
        return ""


def is_trusted_host(host: str) -> bool:
    """Хост принадлежит известной доверенной площадке (или её поддомену)."""
    h = (host or "").lower().strip(".")
    if not h:
        return False
    variants = {h, _decoded_host(h)}
    for base in TRUSTED_HOSTS:
        for candidate in variants:
            if candidate == base or candidate.endswith("." + base):
                return True
    return False


def _tokens(host: str) -> list[str]:
    return [part for part in re.split(r"[.\-_]", host) if part]


def suspicious_reasons(url: str) -> list[str]:
    """Структурные признаки фишинга в URL (без учёта вердикта модели)."""
    normalized = normalize_url(url)
    host = host_of(normalized)
    reasons: list[str] = []
    if not host:
        return reasons
    decoded = _decoded_host(host)

    # IP вместо домена
    try:
        ipaddress.ip_address(host.strip("[]"))
        reasons.append("ip")
    except ValueError:
        pass

    # Подмена бренда: токен бренда в домене, который не входит в доверенные.
    for token in _tokens(decoded):
        for brand in BRAND_TOKENS:
            if len(brand) <= 2:
                hit = token == brand
            else:
                hit = token == brand or token.startswith(brand) or token.endswith(brand)
            if hit:
                reasons.append("brand")
                break
        if "brand" in reasons:
            break

    # Цифры вперемешку с буквами в домене: sberbank-online24, hu991ngface, priz-24.
    labels = decoded.split(".")
    if any(
        not label.startswith("xn--")
        and re.search(r"[a-zа-я]", label)
        and re.search(r"\d", label)
        for label in labels
    ):
        reasons.append("digits")

    # TLD, который массово используют фишеры (в паре с вердиктом модели).
    tld = labels[-1] if labels else ""
    if tld in RISKY_TLDS:
        reasons.append("tld")

    # Короткие ссылки скрывают настоящий адрес.
    plain_host = host[4:] if host.startswith("www.") else host
    if plain_host in SHORTENER_HOSTS:
        reasons.append("shortener")

    # Слова-приманки в пути/строке запроса.
    try:
        parts = urllib.parse.urlsplit(normalized)
        tail = f"{parts.path}?{parts.query}"
    except ValueError:
        tail = ""
    if tail and _PATH_KEYWORDS.search(tail):
        reasons.append("path")

    return reasons


# ── мат: лексиконный сигнал поверх нейросети ────────────────────────────
#
# rubert-tiny-toxicity выдаёт вероятность по В СЕМУ тексту: одно матерное
# слово в длинном нейтральном контексте («…это, блять, окончательно…»)
# размывается ниже порога 0.75 и проскакивает. А слитное написание
# («нахуясука», «отъебисука») BPE-токенизатор вообще не режет на корень, и
# модель видит мусорный токен. Поэтому ниже — консервативный лексикон: пара
# десятков корней, попадание которых означает мат независимо от длины
# текста, склейки с другими словами, leet-замены (н4хуй) или хвостовой
# пунктуации.
#
# Корни делятся на два класса:
#  * "безопасные" (хуй, пизд, бляд, залуп, мудак, ебал/ебать…) — в обычных
#    словах не встречаются, матчится как подстрока в токене;
#  * "бля" — встречается внутри легитимных слов (потреблять, потребитель),
#    поэтому матчится только когда хотя бы с одной стороны граница токена
#    (не буква). «блять» / «сукабля» ловится, «потреблять» — нет.

_CYRILLIC = re.compile(r"[а-яёa-z]")

_SUBSTRING_ROOTS = (
    "хуй", "хуя", "хую", "хуем", "хуе", "хуи", "хуё", "хуев", "хуёв",
    "бляд", "блядищ", "блядск",
    "пизд", "залуп",
    "мудак", "муда", "мудил", "мудозвон",
    "ебал", "ебать", "ебёт", "ебешь", "ебёшь", "ебуч",
    "заеб", "съеб", "уеб", "выеб", "отъеб", "приёб", "разъеб", "приеб",
    "доёб", "наеб", "поеб", "проёб", "разёб",
    "ёбаный", "ёба", "ёбан",
)

_LEET = str.maketrans(
    {"0": "о", "3": "з", "4": "а", "1": "и", "5": "с", "7": "т",
     "$": "с", "@": "а", "+": "т", "!": "и"}
)

_PUNCT = ".,;:!?-_'\"«»()[]{}<>/\\|~*"


def _deobfuscate(text: str) -> str:
    """Нижний регистр, leet→буквы, хвостовая пунктуация/скобки убраны."""
    lowered = (text or "").lower()
    mapped = lowered.translate(_LEET)
    collapsed: list[str] = []
    prev = ""
    for ch in mapped:
        if ch == prev:  # «бляяяя», «пизздец» — повторы свести к одной букве
            continue
        collapsed.append(ch)
        prev = ch
    out = "".join(ch for ch in collapsed if ch not in _PUNCT)
    return out


def _one_sided_boundary(token: str, start: int) -> bool:
    """True, если слева от start или справа от start+3 не буква.

    Для «бля»: «блять» (слева край), «сукабля» (справа край) — мат;
    «потреблять» (с обеих сторон буквы) — легитимное слово, не трогаем.
    """
    left = start == 0 or not _CYRILLIC.match(token[start - 1])
    right = start + 3 >= len(token) or not _CYRILLIC.match(token[start + 3])
    return left or right


def profanity_hits(text: str | None) -> list[str]:
    """Мат в тексте (отдельным словом или слитно с другими) без ложных срабатываний.

    Возвращает короткие имена корней (для summary/причины) или пустой список.
    Сеть/веса не нужны — чистый скан.
    """
    if not text:
        return []
    hits: list[str] = []
    for token in _deobfuscate(text).split():
        for root in _SUBSTRING_ROOTS:
            if root in token:
                hits.append(root)
                break
        if "бля" in token:
            for match in re.finditer("бля", token):
                if _one_sided_boundary(token, match.start()):
                    hits.append("бля")
                    break
    return hits
