# -*- coding: utf-8 -*-
"""Чтение внешней страницы для «Сохранить по ссылке».

Забирает только https-страницы через SSRF-безопасный fetching.py, разбирает
Open Graph, JSON-LD Schema.org, canonical, nopin и license, затем скачивает
картинку с любого публичного https-хоста через тот же SSRF-безопасный fetching
и снимает её размеры и pHash. Никаких внешних библиотек разбора HTML:
стандартный HTMLParser, чтобы не тянуть лишние зависимости и не исполнять
скрипты страницы.
"""

from __future__ import annotations

import io
import json
import re
import time
import urllib.parse
from html.parser import HTMLParser

import numpy as np
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from . import fetching

MAX_PAGE_BYTES = 512 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024

_BLOCK_TAGS = {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
_CC_RE = re.compile(r"creativecommons\.org/licenses/([a-z0-9-]+)/([0-9.]+)", re.I)
_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?([\w-]+)", re.I)
_META_CHARSET_RE = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?([\w-]+)", re.I)


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.links: list[dict[str, str]] = []
        self.title_parts: list[str] = []
        self.jsonld_parts: list[str] = []
        self.scripts: list[str] = []
        self._in_title = False
        self._in_jsonld = False

    def handle_starttag(self, tag: str, attrs) -> None:
        name = tag.lower()
        attrs_map = {str(k).lower(): (v or "") for k, v in attrs}
        if name == "title":
            self._in_title = True
            return
        if name == "meta":
            key = (
                attrs_map.get("property")
                or attrs_map.get("name")
                or attrs_map.get("itemprop")
                or ""
            ).strip().lower()
            content = attrs_map.get("content", "").strip()
            if key:
                self.meta.setdefault(key, content)
            return
        if name == "link":
            rel = attrs_map.get("rel", "").lower()
            href = attrs_map.get("href", "").strip()
            if href:
                self.links.append({"rel": rel, "href": href})
            return
        if name == "script":
            kind = attrs_map.get("type", "").lower()
            if "application/ld+json" in kind:
                self._in_jsonld = True
                self.jsonld_parts = []
            else:
                self.scripts.append(attrs_map.get("src", ""))

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "title":
            self._in_title = False
        elif name == "script" and self._in_jsonld:
            self._in_jsonld = False
            text = "".join(self.jsonld_parts).strip()
            if text:
                self.scripts.append(f"ldjson:{text}")
            self.jsonld_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_jsonld:
            self.jsonld_parts.append(data)


def _clean(text: str | None, limit: int | None = None) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    return value[:limit] if limit else value


def _first_meta(parser: _MetaParser, *keys: str) -> str:
    for key in keys:
        value = parser.meta.get(key.lower(), "").strip()
        if value:
            return value
    return ""


def _link_href(parser: _MetaParser, *rels: str) -> str:
    for link in parser.links:
        rels_in_link = set(link["rel"].split())
        if rels_in_link & set(rels):
            return link["href"].strip()
    return ""


def _absolute(base: str, raw: str, *, only_https: bool = False) -> str:
    if not raw:
        return ""
    try:
        joined = urllib.parse.urljoin(base, raw.strip())
        parts = urllib.parse.urlsplit(joined)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    if only_https and parts.scheme != "https":
        return ""
    if not parts.hostname:
        return ""
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def _iter_objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _iter_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_objects(child)


def _jsonld_objects(parser: _MetaParser) -> list[dict]:
    objects: list[dict] = []
    for raw in parser.scripts:
        if not raw.startswith("ldjson:"):
            continue
        try:
            parsed = json.loads(raw[len("ldjson:") :])
        except (TypeError, ValueError):
            continue
        objects.extend(_iter_objects(parsed))
    return objects


def _jsonld_str(objects: list[dict], *keys: str) -> str:
    for obj in objects:
        for key in keys:
            value = obj.get(key)
            if isinstance(value, str) and value.strip():
                return _clean(value)
            if isinstance(value, dict):
                nested = value.get("name") or value.get("url")
                if isinstance(nested, str) and nested.strip():
                    return _clean(nested)
    return ""


def _jsonld_image(objects: list[dict]) -> str:
    for obj in objects:
        value = obj.get("image")
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for key in ("url", "contentUrl", "@id"):
                nested = value.get(key)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    return item.strip()
                if isinstance(item, dict):
                    for key in ("url", "contentUrl", "@id"):
                        nested = item.get(key)
                        if isinstance(nested, str) and nested.strip():
                            return nested.strip()
    return ""


def _jsonld_license(objects: list[dict]) -> tuple[str, str]:
    for obj in objects:
        value = obj.get("license")
        if isinstance(value, str) and value.strip():
            raw = value.strip()
            if raw.startswith(("http://", "https://")):
                match = _CC_RE.search(raw)
                if match:
                    return f"cc {match.group(1).lower()} {match.group(2)}", raw
                return raw[:60], raw
            return _clean(raw, 60), ""
        if isinstance(value, dict):
            url = value.get("url") or value.get("@id")
            name = value.get("name")
            if isinstance(url, str) and url.strip():
                match = _CC_RE.search(url)
                return (
                    _clean(name, 60) if isinstance(name, str) and name.strip() else
                    (f"cc {match.group(1).lower()} {match.group(2)}" if match else "лицензия"),
                    url.strip(),
                )
            if isinstance(name, str) and name.strip():
                return _clean(name, 60), ""
    return "", ""


def _license_from_href(href: str) -> tuple[str, str]:
    if not href:
        return "", ""
    match = _CC_RE.search(href)
    if match:
        return f"cc {match.group(1).lower()} {match.group(2)}", href
    return "лицензия", href


def _int_attr(value: str) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return 0
    return number if 0 < number <= 20000 else 0


def parse_page_html(html_text: str, base_url: str) -> dict:
    """Разобрать HTML страницы в метаданные пина без сетевых вызовов."""
    parser = _MetaParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        # битый HTML не должен ронять чтение: то, что успели собрать, пригодится
        pass

    objects = _jsonld_objects(parser)
    # стандартный формат запрета — <meta name="pinterest" content="nopin">;
    # старый вариант <meta name="nopin" ...> тоже поддерживаем
    nopin = (
        "nopin" in parser.meta
        or _first_meta(parser, "pinterest").strip().lower() == "nopin"
    )

    title = _clean(
        _first_meta(parser, "og:title", "twitter:title")
        or _jsonld_str(objects, "headline", "name")
        or "".join(parser.title_parts),
        120,
    )
    description = _clean(
        _first_meta(parser, "og:description", "twitter:description", "description")
        or _jsonld_str(objects, "description"),
        2000,
    )
    raw_image = (
        _first_meta(parser, "og:image", "og:image:url", "og:image:secure_url", "twitter:image")
        or _jsonld_image(objects)
    )
    image_url = _absolute(base_url, raw_image, only_https=True)
    canonical_raw = (
        _link_href(parser, "canonical")
        or _first_meta(parser, "og:url")
    )
    canonical_url = _absolute(base_url, canonical_raw) or base_url
    site_name = _clean(
        _first_meta(parser, "og:site_name")
        or urllib.parse.urlsplit(base_url).hostname
        or "",
        80,
    )
    license_text, license_url = _license_from_href(_link_href(parser, "license"))
    if not license_text:
        license_text, license_url = _jsonld_license(objects)

    width = _int_attr(_first_meta(parser, "og:image:width"))
    height = _int_attr(_first_meta(parser, "og:image:height"))
    return {
        "title": title,
        "description": description,
        "image_url": image_url,
        "canonical_url": canonical_url,
        "site_name": site_name,
        "license": license_text,
        "license_url": license_url,
        "image_width": width,
        "image_height": height,
        "nopin": nopin,
    }


def decode_html(data: bytes, content_type: str = "") -> str:
    match = _CHARSET_RE.search(content_type or "")
    encodings: list[str] = []
    if match:
        encodings.append(match.group(1))
    meta_match = _META_CHARSET_RE.search(data[:4096])
    if meta_match:
        try:
            encodings.append(meta_match.group(1).decode("ascii"))
        except UnicodeDecodeError:
            pass
    encodings.extend(["utf-8", "cp1251", "latin-1"])
    for encoding in dict.fromkeys(encodings):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _dct_matrix(size: int) -> np.ndarray:
    k = np.arange(size)[:, None]
    i = np.arange(size)[None, :]
    matrix = np.cos(np.pi * (2 * i + 1) * k / (2 * size))
    matrix[0] *= np.sqrt(1.0 / size)
    matrix[1:] *= np.sqrt(2.0 / size)
    return matrix


def perceptual_hash(image: Image.Image) -> str:
    """64-битный pHash: DCT 32×32 → 8×8 без DC → порог по медиане.

    Свой простой вариант на numpy/Pillow: не тянем imagehash и не зависим от
    внешних сервисов. Пустая строка — картинку не удалось прочитать.
    """
    try:
        gray = image.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
        pixels = np.asarray(gray, dtype=np.float64)
        dct = _dct_matrix(32)
        coeffs = dct @ pixels @ dct.T
        low = coeffs[:8, :8].flatten()
        threshold = float(np.median(low[1:]))
        bits = "".join("1" if value > threshold else "0" for value in low)
        return f"{int(bits, 2):016x}"
    except Exception:
        return ""


def image_dimensions_and_hash(data: bytes) -> tuple[int, int, str]:
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise ValueError("empty image")
            digest = perceptual_hash(img)
            return width, height, digest
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(422, "bad image") from exc


async def read_page(url: str) -> dict:
    """Прочитать публичную https-страницу и вернуть метаданные картинки."""
    page_url = (url or "").strip()
    if not page_url:
        raise HTTPException(400, "bad url")
    async with fetching.make_client() as client:
        body, content_type, final_url = await fetching.fetch_capped_response(
            client,
            page_url,
            max_bytes=MAX_PAGE_BYTES,
            allowed_content_type=("text/html", "application/xhtml+xml"),
        )
        page = parse_page_html(decode_html(body, content_type), final_url)
        if page["nopin"]:
            raise HTTPException(422, "nopin")
        image_url = page["image_url"]
        if not image_url:
            raise HTTPException(422, "no image")
        try:
            urllib.parse.urlsplit(image_url).hostname
        except ValueError:
            raise HTTPException(400, "bad image url")
        # любой публичный https-хост: SSRF-проверка адреса, порт 443, лимит
        # байт и Content-Type image/ уже внутри fetching.fetch_capped_response
        image_body, _image_type, _image_final = await fetching.fetch_capped_response(
            client,
            image_url,
            max_bytes=MAX_IMAGE_BYTES,
            allowed_content_type=("image/",),
        )
        width, height, phash = image_dimensions_and_hash(image_body)
    page.update(
        {
            "page_url": final_url,
            "image_url": image_url,
            "image_bytes": image_body,
            "width": width,
            "height": height,
            "phash": phash,
            "fetch_status": "ok",
            "fetched_at": time.time(),
        }
    )
    return page
