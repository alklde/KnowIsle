from __future__ import annotations

import re
from urllib.parse import urlparse

import trafilatura

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response
from app.core.config import settings

_LOC = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.IGNORECASE | re.DOTALL)
_MAX_SITEMAPS = 10


def _parse_locs(content: bytes) -> list[str]:
    try:
        text = content.decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        raise CollectorError(f"cannot decode sitemap: {exc}") from exc
    return [loc.strip() for loc in _LOC.findall(text)]


async def collect_sitemap(
    url: str,
    *,
    max_pages: int | None = None,
    transport=None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    """Collect pages listed by a sitemap or a sitemap index."""
    limit = min(max(1, max_pages or settings.collector_max_pages), 50)
    seen: list[str] = []
    queue = [url]
    pages: list[str] = []
    while queue and len(pages) < limit:
        sitemap_url = queue.pop(0)
        _, _, body = await fetch_response(
            sitemap_url,
            transport=transport,
            allow_private=allow_private,
            validate=validate,
        )
        locs = _parse_locs(body)
        is_index = sitemap_url.rstrip("/").endswith(("sitemap_index.xml", "sitemap-index.xml")) or (
            len(locs) > 0 and all(loc.rstrip("/").endswith(".xml") for loc in locs[:3])
        )
        if is_index:
            for loc in locs[:_MAX_SITEMAPS]:
                if loc not in seen and loc not in queue:
                    queue.append(loc)
            continue
        pages.extend(loc for loc in locs if loc not in pages)
        pages = pages[:limit]

    if not pages:
        raise CollectorError("sitemap contains no page URLs")

    blocks: list[str] = []
    for page_url in pages:
        try:
            _, content_type, body = await fetch_response(
                page_url,
                transport=transport,
                allow_private=allow_private,
                validate=validate,
            )
        except Exception:  # noqa: BLE001 - one broken page should not kill the batch
            continue
        extracted = trafilatura.extract(decode_body(content_type, body)) or ""
        blocks.append(f"## {page_url}\n\n{extracted[:20000]}")
        if sum(len(block) for block in blocks) > settings.collector_max_bytes:
            break

    if not blocks:
        raise CollectorError("none of the sitemap pages could be fetched")
    parsed = urlparse(url)
    return CollectedDocument(
        title=f"{parsed.netloc} sitemap",
        text="\n\n".join(blocks),
        source_type="sitemap",
        source_uri=url,
        metadata={"page_count": len(blocks), "pages": pages[: len(blocks)], "sitemap": url},
        warnings=[],
    )


__all__ = ["collect_sitemap"]
