from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import McpServer

logger = get_logger(__name__)

MAX_TOOL_RESULT_CHARS = 6000


@dataclass
class McpTool:
    server_name: str
    name: str
    description: str
    input_schema: dict[str, Any]

    @property
    def qualified_name(self) -> str:
        return f"mcp__{self.server_name}__{self.name}"


def _server_fingerprint(server: McpServer) -> str:
    payload = {
        "id": server.id,
        "name": server.name,
        "transport": server.transport,
        "command": server.command,
        "args": server.args,
        "url": server.url,
        "env": server.env,
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


class MCPManager:
    """MCP 连接与调用封装。

    - 工具列表按服务器配置指纹缓存，避免每个对话都启动一次进程/连接；
    - 调用有超时与一次重试，错误统一转成 JSON，不打断 Agent 循环；
    - 连接仍按操作创建，保持生命周期简单，不跨请求共享会话。
    """

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, list[McpTool]]] = {}

    def invalidate(self, server_id: str | None = None) -> None:
        if server_id is None:
            self._cache.clear()
            return
        for key in [key for key in self._cache if key.startswith(f"{server_id}:")]:
            self._cache.pop(key, None)

    async def list_tools(
        self, server: McpServer, *, refresh: bool = False
    ) -> list[McpTool]:
        key = f"{server.id}:{hash(_server_fingerprint(server))}"
        now = time.monotonic()
        cached = self._cache.get(key)
        if not refresh and cached and cached[0] > now:
            return cached[1]
        try:
            tools = await self._with_retry(
                lambda: self._with_timeout(self._list_all(server))
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list MCP tools for %s: %s", server.name, exc)
            return []
        for tool in tools:
            tool.server_name = server.name
        self._cache[key] = (
            now + max(settings.mcp_tool_cache_ttl, 0),
            tools,
        )
        return tools

    async def call_tool(
        self, server: McpServer, name: str, arguments: dict[str, Any]
    ) -> str:
        try:
            text = await self._with_retry(
                lambda: self._with_timeout(
                    self._with_session(server, self._call_tool, name, arguments)
                )
            )
        except TimeoutError:
            logger.warning(
                "MCP tool %s/%s timed out after %ss",
                server.name,
                name,
                settings.mcp_timeout_seconds,
            )
            return json.dumps(
                {
                    "ok": False,
                    "error": f"MCP 调用超时（>{settings.mcp_timeout_seconds}s）",
                    "error_type": "TimeoutError",
                    "server": server.name,
                    "tool": name,
                },
                ensure_ascii=False,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP tool %s/%s failed: %s", server.name, name, exc)
            return json.dumps(
                {
                    "ok": False,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                    "server": server.name,
                    "tool": name,
                },
                ensure_ascii=False,
            )
        if len(text) > MAX_TOOL_RESULT_CHARS:
            text = text[:MAX_TOOL_RESULT_CHARS] + "\n…（结果已截断）"
        return text

    async def health(self, server: McpServer) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            tools = await self._with_timeout(self._list_all(server))
            return {
                "ok": True,
                "server": server.name,
                "transport": server.transport,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "tool_count": len(tools),
                "tools": [tool.name for tool in tools],
                "error": None,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "server": server.name,
                "transport": server.transport,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "tool_count": 0,
                "tools": [],
                "error": f"{type(exc).__name__}: {exc}",
            }

    async def _with_timeout(self, awaitable: Any) -> Any:
        async with asyncio.timeout(settings.mcp_timeout_seconds):
            return await awaitable

    async def _with_retry(self, factory) -> Any:
        attempts = max(0, settings.mcp_call_retries) + 1
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                return await factory()
            except TimeoutError:
                raise
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.2 * (attempt + 1))
        raise last if last else RuntimeError("MCP call failed")

    async def _list_all(self, server: McpServer) -> list[McpTool]:
        return await self._with_session(server, self._list_tools)

    async def _with_session(self, server: McpServer, fn, *args):
        from mcp import ClientSession

        if server.transport == "stdio":
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(
                command=server.command,
                args=list(server.args or []),
                env={**os.environ, **(server.env or {})},
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await fn(session, *args)
        else:
            from mcp.client.sse import sse_client

            async with sse_client(server.url) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await fn(session, *args)

    async def _list_tools(self, session) -> list[McpTool]:
        response = await session.list_tools()
        tools: list[McpTool] = []
        for tool in getattr(response, "tools", []):
            tools.append(
                McpTool(
                    server_name="",
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=getattr(tool, "inputSchema", {}) or {},
                )
            )
        return tools

    async def _call_tool(self, session, name: str, arguments: dict[str, Any]) -> str:
        result = await session.call_tool(name, arguments=arguments)
        parts: list[str] = []
        for content in getattr(result, "content", []) or []:
            text = getattr(content, "text", None)
            if text:
                parts.append(str(text))
        text = "\n".join(parts) if parts else str(result)
        if getattr(result, "isError", False):
            return json.dumps(
                {"error": text or "MCP tool returned an error"}, ensure_ascii=False
            )
        return text


mcp_manager = MCPManager()
