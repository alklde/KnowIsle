from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

from app.collectors.base import CollectorError
from app.core.config import settings

_MAX_REDIRECTS = 5


def validate_url(url: str, *, allow_private: bool = False) -> None:
    """Reject non-HTTP(S) schemes and, by default, SSRF-prone addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise CollectorError("仅支持 http/https 链接")
    host = parsed.hostname
    if not host:
        raise CollectorError("链接缺少主机名")
    if allow_private:
        return
    if host.lower() in {"localhost", "localhost.localdomain"}:
        raise CollectorError("出于安全考虑，不允许访问本机地址")
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise CollectorError(f"无法解析域名 {host}") from exc
    for info in infos:
        address = str(info[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise CollectorError(
                "出于安全考虑，不允许访问内网地址；如为自建服务请设置 "
                "COLLECTOR_ALLOW_PRIVATE_URLS=true"
            )


def decode_body(content_type: str, body: bytes) -> str:
    charset = "utf-8"
    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value:
            charset = value.strip("\"'")
            break
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


async def fetch_response(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    auth: tuple[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    validate: bool = True,
    max_bytes: int | None = None,
    timeout: float | None = None,
    max_redirects: int = _MAX_REDIRECTS,
) -> tuple[str, str, bytes]:
    """Fetch a URL, following redirects with per-hop SSRF validation."""
    limit = max_bytes or settings.collector_max_bytes
    request_headers = {
        "User-Agent": settings.collector_user_agent,
        "Accept-Encoding": "gzip, deflate",
    }
    request_headers.update(headers or {})
    current = url
    async with httpx.AsyncClient(
        timeout=timeout or settings.collector_timeout_seconds,
        follow_redirects=False,
        transport=transport,
        auth=auth,
    ) as client:
        for _ in range(max_redirects + 1):
            if validate:
                await asyncio.to_thread(validate_url, current, allow_private=allow_private)
            resp = await client.request(method, current, headers=request_headers, params=params)
            if resp.is_redirect:
                location = resp.headers.get("location")
                if not location:
                    raise CollectorError("重定向响应缺少 Location 头")
                current = urljoin(current, location)
                continue
            if resp.status_code >= 400:
                raise CollectorError(f"请求失败：HTTP {resp.status_code}")
            content_type = (resp.headers.get("content-type") or "").lower()
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > limit:
                raise CollectorError(f"响应体超过采集上限 {limit} 字节")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    raise CollectorError(f"响应体超过采集上限 {limit} 字节")
                chunks.append(chunk)
            return str(resp.url), content_type, b"".join(chunks)
    raise CollectorError("重定向次数过多")
