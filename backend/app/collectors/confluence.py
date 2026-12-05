from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response

MAX_TEXT_CHARS = 5_000_000
_PAGE_ID = re.compile(r"/pages/(\d+)")


def _resolve_target(url: str, options: dict[str, Any]) -> tuple[str, str, str, str]:
    base = str(options.get("base_url") or "").strip().rstrip("/")
    page_id = str(options.get("page_id") or "").strip()
    parsed = urlparse(url)
    if not page_id:
        match = _PAGE_ID.search(parsed.path)
        if match:
            page_id = match.group(1)
        else:
            page_id = parse_qs(parsed.query).get("pageId", [""])[0]
    if not base and parsed.scheme and parsed.netloc:
        base = f"{parsed.scheme}://{parsed.netloc}"
    if base and "atlassian.net" in base and not base.endswith("/wiki"):
        base = f"{base}/wiki"
    if not page_id.isdigit():
        raise CollectorError("无法识别 Confluence 页面 ID")
    username = str(options.get("username") or "").strip()
    api_token = str(options.get("api_token") or "").strip()
    if not username or not api_token:
        raise CollectorError("Confluence 采集需要填写用户名与 API Token")
    return base, page_id, username, api_token


async def collect_confluence(
    url: str,
    *,
    options: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    options = options or {}
    base, page_id, username, api_token = _resolve_target(url, options)
    endpoint = (
        f"{base}/rest/api/content/{page_id}"
        "?expand=body.storage,title,space,version"
    )
    _, content_type, body = await fetch_response(
        endpoint,
        auth=(username, api_token),
        transport=transport,
        allow_private=allow_private,
        validate=validate,
    )
    try:
        data = json.loads(decode_body(content_type, body))
    except json.JSONDecodeError as exc:
        raise CollectorError("Confluence 返回的不是有效 JSON") from exc
    title = data.get("title") or f"Confluence {page_id}"
    storage = ((data.get("body") or {}).get("storage") or {}).get("value") or ""
    soup = BeautifulSoup(storage, "html.parser")
    text = "\n".join(
        line.strip() for line in soup.get_text("\n").splitlines() if line.strip()
    )
    if not text:
        raise CollectorError("Confluence 页面没有正文内容")
    space = (data.get("space") or {}).get("key") or ""
    version = (data.get("version") or {}).get("number")
    return CollectedDocument(
        title=title,
        text=text[:MAX_TEXT_CHARS],
        source_type="confluence",
        source_uri=url,
        metadata={"page_id": page_id, "space": space, "version": version},
    )
