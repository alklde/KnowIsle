from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.confluence import collect_confluence
from app.collectors.github import collect_github
from app.collectors.gitlab import collect_gitlab
from app.collectors.rss import collect_rss
from app.collectors.sitemap import collect_sitemap
from app.collectors.web import collect_web
from app.collectors.youtube import collect_youtube
from app.core.config import settings
from app.db.models import Document, User, Workspace, WorkspaceDocument
from app.services.ingestion import MAX_TEXT_CHARS, queue_embedding

COLLECTOR_SPECS: list[dict[str, Any]] = [
    {
        "id": "web",
        "label": "网页 / 站点",
        "description": "抓取网页正文；可选抓取同站链接（限一层）",
        "fields": [
            {
                "key": "url",
                "label": "网页链接",
                "type": "string",
                "required": True,
                "secret": False,
                "placeholder": "https://example.com/docs",
                "help": "",
            },
            {
                "key": "crawl",
                "label": "抓取同站链接",
                "type": "boolean",
                "required": False,
                "secret": False,
                "placeholder": "",
                "help": "仅抓取首屏页面中的同域名链接，最多 max_pages 页",
                "default": False,
            },
            {
                "key": "max_pages",
                "label": "最多页数",
                "type": "number",
                "required": False,
                "secret": False,
                "placeholder": "5",
                "help": "",
                "default": 5,
            },
        ],
    },
    {
        "id": "youtube",
        "label": "YouTube",
        "description": "读取视频标题与字幕",
        "fields": [
            {
                "key": "url",
                "label": "视频链接",
                "type": "string",
                "required": True,
                "secret": False,
                "placeholder": "https://www.youtube.com/watch?v=...",
                "help": "",
            },
            {
                "key": "languages",
                "label": "字幕语言优先级",
                "type": "string",
                "required": False,
                "secret": False,
                "placeholder": "zh-Hans,zh,en",
                "help": "逗号分隔",
            },
        ],
    },
    {
        "id": "github",
        "label": "GitHub 仓库",
        "description": "采集 README 与仓库中的 Markdown / 文本文件",
        "fields": [
            {
                "key": "url",
                "label": "仓库链接",
                "type": "string",
                "required": True,
                "secret": False,
                "placeholder": "https://github.com/owner/repo",
                "help": "支持 /tree/<branch>/<path> 形式",
            },
            {
                "key": "token",
                "label": "Access Token",
                "type": "string",
                "required": False,
                "secret": True,
                "placeholder": "ghp_...（私有仓库或避免限流时填写）",
                "help": "",
            },
            {
                "key": "branch",
                "label": "分支",
                "type": "string",
                "required": False,
                "secret": False,
                "placeholder": "默认分支",
                "help": "",
            },
            {
                "key": "path",
                "label": "子目录",
                "type": "string",
                "required": False,
                "secret": False,
                "placeholder": "docs/",
                "help": "",
            },
        ],
    },
    {
        "id": "confluence",
        "label": "Confluence",
        "description": "按页面 ID 采集 Confluence 页面正文",
        "fields": [
            {
                "key": "url",
                "label": "页面链接 / 站点",
                "type": "string",
                "required": True,
                "secret": False,
                "placeholder": "https://your.atlassian.net/wiki/spaces/.../pages/12345",
                "help": "",
            },
            {
                "key": "page_id",
                "label": "页面 ID",
                "type": "string",
                "required": False,
                "secret": False,
                "placeholder": "可从链接自动识别",
                "help": "",
            },
            {
                "key": "username",
                "label": "用户名 / 邮箱",
                "type": "string",
                "required": True,
                "secret": False,
                "placeholder": "you@example.com",
                "help": "",
            },
            {
                "key": "api_token",
                "label": "API Token",
                "type": "string",
                "required": True,
                "secret": True,
                "placeholder": "",
                "help": "仅用于本次请求，不会写入数据库",
            },
        ],
    },
    {
        "id": "rss",
        "label": "RSS / Atom",
        "description": "抓取订阅源，索引标题、链接与摘要",
        "fields": [
            {"key": "max_items", "label": "最多条目", "type": "number", "default": 20},
        ],
    },
    {
        "id": "sitemap",
        "label": "Sitemap",
        "description": "读取 sitemap.xml（含 sitemap index）并抓取页面正文",
        "fields": [
            {"key": "max_pages", "label": "最多页面", "type": "number", "default": 10},
        ],
    },
    {
        "id": "gitlab",
        "label": "GitLab 仓库",
        "description": "采集 GitLab 项目的 README 与 Markdown 文档",
        "fields": [
            {"key": "token", "label": "Access Token", "type": "string", "secret": True},
            {"key": "branch", "label": "分支", "type": "string"},
            {"key": "path", "label": "子目录", "type": "string"},
            {"key": "base_url", "label": "GitLab 地址", "type": "string", "default": "https://gitlab.com"},
        ],
    },
]

_COLLECTOR_IDS = {spec["id"] for spec in COLLECTOR_SPECS}
_ILLEGAL_FILENAME = re.compile(r'[\\/:*?"<>|\s]+')


def collector_catalog() -> list[dict[str, Any]]:
    return [dict(spec) for spec in COLLECTOR_SPECS]


def _filename(title: str) -> str:
    base = _ILLEGAL_FILENAME.sub("_", title).strip("._") or "collected"
    return f"{base[:80]}.md"


async def collect(
    source_type: str,
    url: str,
    options: dict[str, Any] | None = None,
    *,
    validate: bool = True,
) -> CollectedDocument:
    options = options or {}
    kind = (source_type or "").strip().lower()
    if kind not in _COLLECTOR_IDS:
        raise CollectorError(f"未知的采集器类型：{source_type}")
    allow_private = settings.collector_allow_private_urls
    if kind == "web":
        return await collect_web(
            url,
            crawl=bool(options.get("crawl")),
            max_pages=int(options.get("max_pages") or settings.collector_max_pages),
            allow_private=allow_private,
            validate=validate,
        )
    if kind == "youtube":
        return await collect_youtube(
            url,
            languages=options.get("languages") or None,
            allow_private=allow_private,
            validate=validate,
        )
    if kind == "rss":
        return await collect_rss(
            url,
            max_items=int(options.get("max_items") or settings.rss_max_items),
            allow_private=allow_private,
            validate=validate,
        )
    if kind == "sitemap":
        return await collect_sitemap(
            url,
            max_pages=int(options.get("max_pages") or settings.collector_max_pages),
            allow_private=allow_private,
            validate=validate,
        )
    if kind == "gitlab":
        return await collect_gitlab(
            url,
            token=str(options.get("token") or ""),
            branch=str(options.get("branch") or ""),
            path=str(options.get("path") or ""),
            base_url=str(options.get("base_url") or ""),
            allow_private=allow_private,
            validate=validate,
        )
    if kind == "github":
        return await collect_github(
            url,
            token=str(options.get("token") or ""),
            branch=str(options.get("branch") or ""),
            path=str(options.get("path") or ""),
            allow_private=allow_private,
            validate=validate,
        )
    return await collect_confluence(
        url,
        options=options,
        allow_private=allow_private,
        validate=validate,
    )


_SECRET_KEYS = {"token", "api_token", "username", "password", "secret", "access_token"}


def public_source_options(options: dict[str, Any] | None) -> dict[str, Any]:
    """Persist only non-secret options so scheduled sync never stores credentials."""
    return {
        key: value
        for key, value in (options or {}).items()
        if key.lower() not in _SECRET_KEYS and value not in (None, "")
    }


async def ingest_collected(
    db: AsyncSession,
    *,
    user: User,
    collected: CollectedDocument,
    workspace: Workspace | None = None,
    async_mode: bool = True,
    source_options: dict[str, Any] | None = None,
) -> tuple[Document, WorkspaceDocument | None, bool]:
    text = collected.text.strip()
    if not text:
        raise CollectorError("采集结果为空，未写入知识库")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()

    result = await db.execute(
        select(Document)
        .where(Document.content_hash == content_hash, Document.uploaded_by == user.id)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    document = result.scalar_one_or_none()
    deduplicated = document is not None
    metadata = {
        "collector": collected.source_type,
        "source_uri": collected.source_uri,
        "warnings": collected.warnings,
        **(collected.metadata or {}),
    }
    sync_config = {
        "source_type": collected.source_type,
        "url": collected.source_uri,
        "options": public_source_options(source_options),
    }
    if document is not None:
        document.source_uri = collected.source_uri or document.source_uri
        document.source_config = sync_config
        document.doc_metadata = {
            **(document.doc_metadata or {}),
            **metadata,
            "last_collected_at": datetime.now(UTC).isoformat(),
        }
    else:
        doc_id = str(uuid.uuid4())
        collected_dir = settings.collected_dir
        collected_dir.mkdir(parents=True, exist_ok=True)
        path = collected_dir / f"{doc_id}.md"
        path.write_text(text, encoding="utf-8")
        document = Document(
            id=doc_id,
            title=(collected.title or "采集文档").strip()[:200],
            filename=_filename(collected.title or "collected"),
            source_type=collected.source_type,
            source_uri=collected.source_uri,
            mime="text/markdown",
            content_hash=content_hash,
            size_bytes=len(text.encode("utf-8")),
            status="uploaded",
            storage_path=str(path),
            uploaded_by=user.id,
            doc_metadata=metadata,
            source_config=sync_config,
        )
        db.add(document)
        await db.flush()

    link: WorkspaceDocument | None = None
    if workspace is not None:
        link = await queue_embedding(
            db, workspace=workspace, document=document, async_mode=async_mode
        )
    await db.commit()
    await db.refresh(document)
    if link is not None:
        await db.refresh(link)
    return document, link, deduplicated


def _sync_metadata(collected: CollectedDocument) -> dict[str, Any]:
    return {
        "collector": collected.source_type,
        "source_uri": collected.source_uri,
        "warnings": collected.warnings,
        **(collected.metadata or {}),
        "last_collected_at": datetime.now(UTC).isoformat(),
    }


async def refresh_collected(
    db: AsyncSession,
    *,
    document: Document,
    collected: CollectedDocument,
    workspace: Workspace,
    async_mode: bool = True,
) -> WorkspaceDocument | None:
    """Replace a synced document's body in place, then re-embed it."""
    text = collected.text.strip()
    if not text:
        raise CollectorError("采集结果为空，保留旧内容")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    path = Path(document.storage_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    document.title = (collected.title or document.title)[:200]
    document.source_uri = collected.source_uri or document.source_uri
    document.content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    document.size_bytes = len(text.encode("utf-8"))
    document.doc_metadata = {**(document.doc_metadata or {}), **_sync_metadata(collected)}
    document.last_synced_at = datetime.now(UTC)
    document.status = "uploaded"
    return await queue_embedding(
        db, workspace=workspace, document=document, async_mode=async_mode
    )


__all__ = [
    "CollectedDocument",
    "CollectorError",
    "collect",
    "collector_catalog",
    "ingest_collected",
    "refresh_collected",
]
