# -*- coding: utf-8 -*-
"""SSRF-безопасный fetch внешних https-ресурсов.

Вынесено из media.py, чтобы тем же кодом пользовались и медиатека, и
чтение страниц для «сохранить по ссылке» (backend/pagereader.py), и ингест
фидов (backend/ingest.py). Правила одинаковые для всех:

* только https и порт 443;
* адрес обязан быть публичным (никаких 127/8, 10/8, 172.16/12, 192.168/16,
  169.254, IPv6-аналогов) — проверяются ВСЕ ответы DNS;
* соединяемся с проверенным IP (pinning), Host/SNI остаются доменными:
  DNS-rebinding между проверкой и запросом больше не участвует;
* редиректы сопровождаем сами (до 3) и проверяем каждый хоп;
* потоковое чтение с потолком в байтах.
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse

import httpx
from fastapi import HTTPException

from .images import FETCHER_USER_AGENT
from .sslctx import shared_ssl_context

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 3
URL_FETCH_TIMEOUT_S = 20.0
# Потолок по умолчанию: ответ хостинга может быть любого размера, а читаем
# его в память одного воркера. Страницы читаем с меньшим лимитом.
MAX_FETCH_BYTES = 10 * 1024 * 1024


def resolve(url: str) -> tuple[str, str, str]:
    """Разобрать https-ссылку и проверить её адрес.

    Возвращает (хост, IP для подключения, абсолютный адрес запроса).
    """
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        raise HTTPException(400, "bad url")
    if parts.scheme != "https":
        raise HTTPException(400, "url must be https")
    host = parts.hostname or ""
    if not host:
        raise HTTPException(400, "bad url")
    try:
        port = parts.port or 443
    except ValueError:
        raise HTTPException(400, "bad url")
    if port != 443:
        raise HTTPException(400, "only port 443 is allowed")
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise HTTPException(400, "host not resolved")
    addresses: list[str] = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            raise HTTPException(400, "bad address")
        if not ip.is_global:
            raise HTTPException(400, "address not allowed")
        addresses.append(ip.compressed)
    if not addresses:
        raise HTTPException(400, "host not resolved")
    netloc = f"[{host}]" if ":" in host else host
    path = parts.path or "/"
    target = urllib.parse.urlunsplit(("https", netloc, path, parts.query, ""))
    return host, addresses[0], target


def public_https(url: str) -> str:
    """https + хост, который смотрит в публичный адрес (без allowlist)."""
    resolve(url)
    return url


def make_client() -> httpx.AsyncClient:
    """Клиент с нашим UA: Wikimedia требует описательный (robot policy)."""
    return httpx.AsyncClient(
        verify=shared_ssl_context(),
        timeout=URL_FETCH_TIMEOUT_S,
        follow_redirects=False,  # хопы сопровождаем сами
        headers={"User-Agent": FETCHER_USER_AGENT},
    )


async def fetch_capped_response(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int = MAX_FETCH_BYTES,
    *,
    allowed_content_type: str | tuple[str, ...] | None = None,
) -> tuple[bytes, str, str]:
    """Скачать с потоковым чтением и потолком в байтах.

    Возвращает (тело, Content-Type, финальный URL после редиректов) — последние
    два нужны чтению страниц для «Сохранить по ссылке».
    """
    host, ip, target = resolve(url)
    for _ in range(MAX_REDIRECTS + 1):
        parts = urllib.parse.urlsplit(target)
        # IPv6-адрес в URL обязан быть в квадратных скобках: без них
        # urlsplit принимает «2606» за хост, а порт падает с ValueError
        ip_host = f"[{ip}]" if ":" in ip else ip
        pinned = f"https://{ip_host}{parts.path}"
        if parts.query:
            pinned += "?" + parts.query
        async with client.stream(
            "GET",
            pinned,
            headers={"Host": host},
            extensions={"sni_hostname": host},
        ) as res:
            if res.status_code in REDIRECT_STATUSES:
                location = res.headers.get("location")
                if not location:
                    raise HTTPException(502, "redirect without location")
                # редирект проверяется наравне с первым адресом: иначе один
                # 302 уводит на 127.0.0.1:8000 и проверка не нужна
                host, ip, target = resolve(urllib.parse.urljoin(target, location))
                continue
            if res.status_code >= 400:
                raise HTTPException(502, f"upstream {res.status_code}")
            content_type = res.headers.get("content-type", "")
            if allowed_content_type is not None:
                allowed = (
                    (allowed_content_type,)
                    if isinstance(allowed_content_type, str)
                    else allowed_content_type
                )
                media_type = content_type.split(";")[0].strip().lower()
                if not any(media_type.startswith(prefix.lower()) for prefix in allowed):
                    raise HTTPException(422, "unexpected content type")
            content = bytearray()
            async for chunk in res.aiter_bytes(64 * 1024):
                content += chunk
                if len(content) > max_bytes:
                    raise HTTPException(413, "file too large")
            return bytes(content), content_type, target
    raise HTTPException(400, "too many redirects")


async def fetch_capped(
    client: httpx.AsyncClient, url: str, max_bytes: int = MAX_FETCH_BYTES
) -> bytes:
    """Скачать с потоковым чтением и потолком в байтах."""
    body, _content_type, _final_url = await fetch_capped_response(client, url, max_bytes)
    return body
