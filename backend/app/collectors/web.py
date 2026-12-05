from __future__ import annotations

import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response
from app.core.config import settings
from app.parsers.loader import parse_file

MAX_TEXT_CHARS = 5_000_000
_BINARY_EXTENSIONS = {
    ".pdf",
    ".zip",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".mp4",
    ".mp3",
    ".docx",
    ".xlsx",
    ".pptx",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
}


def _extract_html(html: str, url: str) -> tuple[str, str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = urljoin(url, anchor["href"])
        parsed = urlparse(href)
        if parsed.scheme not in {"http", "https"}:
            continue
        if parsed.netloc and parsed.netloc != urlparse(url).netloc:
            continue
        if Path(parsed.path.lower()).suffix in _BINARY_EXTENSIONS:
            continue
        links.append(href.split("#", 1)[0])
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = ""
    try:
        import trafilatura

        text = trafilatura.extract(html, url=url, include_comments=False) or ""
    except Exception:  # noqa: BLE001 - optional dependency / parse failure
        text = ""
    if not text.strip():
        text = soup.get_text("\n")
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return title, text, links


async def _pdf_text(body: bytes, url: str) -> tuple[str, str]:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as handle:
        handle.write(body)
        temp_path = Path(handle.name)
    try:
        parsed = await parse_file(temp_path, "web-document.pdf", "application/pdf")
    finally:
        temp_path.unlink(missing_ok=True)
    return parsed.title or Path(urlparse(url).path).stem or url, parsed.text


async def collect_web(
    url: str,
    *,
    crawl: bool = False,
    max_pages: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    """Collect a single web page, optionally following same-site links."""
    final_url, content_type, body = await fetch_response(
        url, transport=transport, allow_private=allow_private, validate=validate
    )
    if "application/pdf" in content_type:
        title, text = await _pdf_text(body, final_url)
        return CollectedDocument(
            title=title or "网页 PDF",
            text=text[:MAX_TEXT_CHARS],
            source_type="web",
            source_uri=final_url,
            metadata={"content_type": content_type, "format": "pdf"},
        )
    if not (
        "html" in content_type
        or "xml" in content_type
        or content_type.startswith("text/")
        or not content_type
    ):
        raise CollectorError(f"不支持的网页内容类型：{content_type}")

    html = decode_body(content_type, body)
    title, text, links = _extract_html(html, final_url)
    warnings: list[str] = []
    pages: list[dict[str, str]] = [
        {"url": final_url, "title": title or final_url, "chars": str(len(text))}
    ]
    sections = [text] if text else []
    if crawl and text:
        limit = max(1, min(max_pages or settings.collector_max_pages, 50))
        seen = {final_url}
        for link in links:
            if len(pages) >= limit:
                break
            if link in seen:
                continue
            seen.add(link)
            try:
                page_url, page_type, page_body = await fetch_response(
                    link,
                    transport=transport,
                    allow_private=allow_private,
                    validate=validate,
                )
                if "html" not in page_type and not page_type.startswith("text/"):
                    continue
                page_html = decode_body(page_type, page_body)
                page_title, page_text, _ = _extract_html(page_html, page_url)
                if not page_text.strip():
                    continue
                sections.append(f"## {page_title or page_url}\n\n{page_url}\n\n{page_text}")
                pages.append(
                    {
                        "url": page_url,
                        "title": page_title or page_url,
                        "chars": str(len(page_text)),
                    }
                )
            except (CollectorError, httpx.HTTPError) as exc:
                warnings.append(f"跳过 {link}：{exc}")
    combined = "\n\n".join(section for section in sections if section).strip()
    if not combined:
        raise CollectorError("网页没有可提取的正文内容")
    return CollectedDocument(
        title=title or final_url,
        text=combined[:MAX_TEXT_CHARS],
        source_type="web",
        source_uri=final_url,
        metadata={
            "content_type": content_type,
            "pages": pages,
            "crawled": bool(crawl),
        },
        warnings=warnings,
    )
