# Чтение внешней страницы для «Сохранить по ссылке»: разбор метаданных и
# SSRF-граница. Сеть не трогаем: HTTP-слой подменяется заглушкой, а проверка
# адресов идёт через настоящий backend.fetching с подменённым DNS.

import asyncio
import socket

import pytest
from fastapi import HTTPException

from conftest import PNG

from backend import fetching, pagereader


class _FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


def _fake_transport(monkeypatch, page_html: str, page_type: str = "text/html; charset=utf-8",
                    image: bytes = PNG, image_type: str = "image/png", seen: list | None = None):
    async def fake_fetch(_client, url, max_bytes=0, **kwargs):
        if seen is not None:
            seen.append(url)
        if url.endswith("/page") or "/article" in url:
            return page_html.encode("utf-8"), page_type, url
        return image, image_type, url

    monkeypatch.setattr(fetching, "make_client", lambda: _FakeClient())
    monkeypatch.setattr(fetching, "fetch_capped_response", fake_fetch)


def test_parse_page_extracts_og_canonical_and_license():
    html = """
    <html><head>
      <title>Заголовок страницы</title>
      <meta property="og:title" content="Дом у моря">
      <meta property="og:description" content="Светлый интерьер с террасой">
      <meta property="og:image" content="/images/house.png">
      <meta property="og:image:width" content="1200">
      <meta property="og:image:height" content="1600">
      <meta property="og:site_name" content="Example">
      <link rel="canonical" href="/posts/42">
      <link rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/">
    </head><body></body></html>
    """
    page = pagereader.parse_page_html(html, "https://example.test/posts/42?utm=1")
    assert page["title"] == "Дом у моря"
    assert page["description"] == "Светлый интерьер с террасой"
    assert page["image_url"] == "https://example.test/images/house.png"
    assert page["canonical_url"] == "https://example.test/posts/42"
    assert page["site_name"] == "Example"
    assert page["license"] == "cc by-sa 4.0"
    assert page["license_url"].startswith("https://creativecommons.org/licenses/by-sa/4.0")
    assert page["image_width"] == 1200 and page["image_height"] == 1600
    assert page["nopin"] is False


def test_parse_page_jsonld_fallback_and_nopin():
    html = """
    <html><head>
      <title>Фолбэк</title>
      <meta name="nopin" content="nopin">
      <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Article",
         "headline":"Статья из разметки",
         "description":"Описание из JSON-LD",
         "image":{"@type":"ImageObject","url":"https://upload.wikimedia.org/x.png"},
         "license":"https://creativecommons.org/licenses/by/4.0/"}
      </script>
    </head></html>
    """
    page = pagereader.parse_page_html(html, "https://blog.test/a")
    assert page["title"] == "Статья из разметки"
    assert page["description"] == "Описание из JSON-LD"
    assert page["image_url"] == "https://upload.wikimedia.org/x.png"
    assert page["license"] == "cc by 4.0"
    assert page["nopin"] is True


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/page",
        "https://127.0.0.1/page",
        "https://10.0.0.5/page",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/page",
        "file:///etc/passwd",
    ],
)
def test_read_page_rejects_non_public_or_non_https(monkeypatch, url):
    def private_dns(host, port, **_kwargs):
        # для доменных имён возвращаем приватный адрес, для IP — сам IP
        address = host if host.replace(".", "").isdigit() else "127.0.0.1"
        if ":" in address:
            address = "::1"
        return [(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    monkeypatch.setattr(socket, "getaddrinfo", private_dns)
    with pytest.raises(HTTPException) as err:
        asyncio.run(pagereader.read_page(url))
    assert err.value.status_code == 400


def test_read_page_fetches_image_and_returns_dimensions_and_hash(monkeypatch):
    page_html = """
    <html><head>
      <meta property="og:title" content="Пин со страницы">
      <meta property="og:image" content="https://upload.wikimedia.org/a.png">
      <link rel="canonical" href="https://blog.test/page">
    </head></html>
    """
    seen: list[str] = []
    _fake_transport(monkeypatch, page_html, seen=seen)
    page = asyncio.run(pagereader.read_page("https://blog.test/page"))
    assert page["title"] == "Пин со страницы"
    assert page["image_url"] == "https://upload.wikimedia.org/a.png"
    assert page["canonical_url"] == "https://blog.test/page"
    assert page["width"] >= 1 and page["height"] >= 1
    assert len(page["phash"]) == 16
    assert seen[0] == "https://blog.test/page"
    assert seen[1] == "https://upload.wikimedia.org/a.png"


def test_read_page_rejects_nopin_before_image_fetch(monkeypatch):
    page_html = '<html><head><meta name="nopin" content="nopin"><meta property="og:image" content="https://upload.wikimedia.org/a.png"></head></html>'
    seen: list[str] = []
    _fake_transport(monkeypatch, page_html, seen=seen)
    with pytest.raises(HTTPException) as err:
        asyncio.run(pagereader.read_page("https://blog.test/page"))
    assert err.value.status_code == 422
    assert err.value.detail == "nopin"
    assert seen == ["https://blog.test/page"]


def test_read_page_allows_image_host_outside_old_allowlist(monkeypatch):
    page_html = '<html><head><meta property="og:image" content="https://example.com/a.png"></head></html>'
    seen: list[str] = []
    _fake_transport(monkeypatch, page_html, seen=seen)
    page = asyncio.run(pagereader.read_page("https://blog.test/page"))
    assert page["image_url"] == "https://example.com/a.png"
    assert page["width"] >= 1 and page["height"] >= 1
    assert page["image_bytes"]
    assert seen == ["https://blog.test/page", "https://example.com/a.png"]


def test_phash_stable_for_same_image_and_differs_for_other():
    from PIL import Image

    first = pagereader.perceptual_hash(Image.new("RGB", (32, 32), (10, 20, 30)))
    again = pagereader.perceptual_hash(Image.new("RGB", (32, 32), (10, 20, 30)))
    assert len(first) == 16 and first == again
    other = pagereader.perceptual_hash(Image.linear_gradient("L").resize((32, 32)))
    assert other != first
