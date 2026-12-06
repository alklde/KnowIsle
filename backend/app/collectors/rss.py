from __future__ import annotations

from datetime import UTC, datetime

import feedparser

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import fetch_response
from app.core.config import settings


def _entry_text(entry: dict) -> str:
    summary = entry.get("summary") or ""
    content = ""
    if entry.get("content"):
        content = "\n".join(part.get("value", "") for part in entry["content"])
    return (content or summary).strip()


async def collect_rss(
    url: str,
    *,
    max_items: int | None = None,
    transport=None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    """Collect an RSS/Atom feed without fetching each article."""
    _, _, body = await fetch_response(
        url,
        transport=transport,
        allow_private=allow_private,
        validate=validate,
    )
    parsed = feedparser.parse(body)
    if parsed.bozo and not parsed.entries:
        raise CollectorError(f"invalid feed: {parsed.get('bozo_exception', 'parse error')}")

    limit = min(max(1, max_items or settings.rss_max_items), 100)
    entries = parsed.entries[:limit]
    blocks: list[str] = []
    links: list[str] = []
    for entry in entries:
        title = (entry.get("title") or "Untitled").strip()
        link = entry.get("link") or ""
        body = _entry_text(entry)
        links.append(link)
        blocks.append(f"## {title}\n\n{link}\n\n{body}".strip())

    if not blocks:
        raise CollectorError("feed contains no readable entries")
    text = "\n\n".join(blocks)
    if len(text) > settings.collector_max_bytes:
        text = text[: settings.collector_max_bytes]
    title = (parsed.feed.get("title") or url).strip()
    return CollectedDocument(
        title=title,
        text=text,
        source_type="rss",
        source_uri=url,
        metadata={
            "feed_title": title,
            "entry_count": len(entries),
            "links": links,
            "collected_at": datetime.now(UTC).isoformat(),
        },
        warnings=["only feed summaries are indexed; full-article fetch is not enabled"],
    )


__all__ = ["collect_rss"]
