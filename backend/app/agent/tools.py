from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Document, Workspace
from app.parsers.loader import parse_file
from app.services.retrieval import retrieve

logger = get_logger(__name__)

MAX_TOOL_OUTPUT = 6000


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Awaitable[Any]]

    def spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolContext:
    db: AsyncSession
    workspace: Workspace
    user_id: str


class ToolRegistry:
    def __init__(self, context: ToolContext) -> None:
        self.context = context
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def specs(self) -> list[dict[str, Any]]:
        return [tool.spec() for tool in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools.keys())

    async def execute(self, name: str, arguments: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)
        try:
            result = await tool.handler(**arguments)
        except TypeError as exc:
            return json.dumps({"error": f"invalid arguments: {exc}"}, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tool %s failed: %s", name, exc)
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
        if isinstance(result, str):
            return result[:MAX_TOOL_OUTPUT]
        return json.dumps(result, ensure_ascii=False, default=str)[:MAX_TOOL_OUTPUT]


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            return False
    return True


def build_builtin_tools(registry: ToolRegistry) -> None:
    ctx = registry.context

    async def search_workspace_documents(query: str, top_n: int = 5) -> Any:
        hits, _ = await retrieve(ctx.db, ctx.workspace, query, top_n=top_n)
        return [
            {
                "document_id": hit.payload.get("document_id"),
                "title": hit.payload.get("title"),
                "page": hit.payload.get("page"),
                "chunk_index": hit.payload.get("chunk_index"),
                "score": round(hit.score, 4),
                "text": hit.text[:2000],
            }
            for hit in hits
        ]

    async def read_document(document_id: str, max_chars: int = 4000) -> Any:
        result = await ctx.db.execute(select(Document).where(Document.id == document_id))
        document = result.scalar_one_or_none()
        if document is None:
            return {"error": "document not found"}
        path = Path(document.storage_path)
        if not path.exists():
            return {"error": "document file missing"}
        parsed = await parse_file(path, document.filename, document.mime)
        return {
            "document_id": document.id,
            "title": document.title,
            "text": parsed.text[: max(500, min(max_chars, 12000))],
        }

    async def fetch_url(url: str, max_chars: int = 4000) -> Any:
        parsed_url = urlparse(url)
        if parsed_url.scheme not in {"http", "https"}:
            return {"error": "only http/https URLs are allowed"}
        host = parsed_url.hostname or ""
        ok = await asyncio.to_thread(_is_public_host, host)
        if not ok:
            return {"error": "URL host is not allowed (private or unresolvable)"}
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "KnowAss-Agent/1.0"})
            resp.raise_for_status()
            text = resp.text
        return {"url": url, "text": text[: max(500, min(max_chars, 12000))]}

    async def list_workspace_documents() -> Any:
        from app.db.models import WorkspaceDocument

        result = await ctx.db.execute(
            select(WorkspaceDocument).where(
                WorkspaceDocument.workspace_id == ctx.workspace.id
            )
        )
        links = list(result.scalars())
        doc_ids = [link.document_id for link in links if link.status == "embedded"]
        if not doc_ids:
            return []
        docs_result = await ctx.db.execute(select(Document).where(Document.id.in_(doc_ids)))
        return [
            {"document_id": d.id, "title": d.title, "filename": d.filename}
            for d in docs_result.scalars()
        ]

    registry.register(
        Tool(
            name="search_workspace_documents",
            description="在当前工作区的知识库中检索相关文档片段。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题"},
                    "top_n": {"type": "integer", "description": "返回片段数量", "default": 5},
                },
                "required": ["query"],
            },
            handler=search_workspace_documents,
        )
    )
    registry.register(
        Tool(
            name="read_document",
            description="读取某个已上传文档的正文（可指定最大字符数）。",
            parameters={
                "type": "object",
                "properties": {
                    "document_id": {"type": "string"},
                    "max_chars": {"type": "integer", "default": 4000},
                },
                "required": ["document_id"],
            },
            handler=read_document,
        )
    )
    registry.register(
        Tool(
            name="list_workspace_documents",
            description="列出当前工作区已嵌入的文档。",
            parameters={"type": "object", "properties": {}},
            handler=list_workspace_documents,
        )
    )
    registry.register(
        Tool(
            name="fetch_url",
            description="抓取一个公开网页的文本内容。仅允许 http/https 公网地址。",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_chars": {"type": "integer", "default": 4000},
                },
                "required": ["url"],
            },
            handler=fetch_url,
        )
    )
