from __future__ import annotations

import asyncio
import json

from app.agent.mcp_client import MCPManager, McpTool


class FakeServer:
    id = "srv-1"
    name = "fake"
    transport = "stdio"
    command = "fake"
    args: list[str] = []
    url = ""
    env: dict[str, str] = {}
    enabled = True


def _tool(name: str = "echo") -> McpTool:
    return McpTool(
        server_name="fake", name=name, description="echo", input_schema={"type": "object"}
    )


async def test_tool_list_is_cached_and_refreshable(monkeypatch):
    manager = MCPManager()
    calls = 0

    async def fake_list(server):
        nonlocal calls
        calls += 1
        return [_tool()]

    monkeypatch.setattr(manager, "_list_all", fake_list)
    assert [tool.name for tool in await manager.list_tools(FakeServer())] == ["echo"]
    assert [tool.name for tool in await manager.list_tools(FakeServer())] == ["echo"]
    assert calls == 1
    await manager.list_tools(FakeServer(), refresh=True)
    assert calls == 2
    manager.invalidate("srv-1")
    await manager.list_tools(FakeServer())
    assert calls == 3


async def test_call_tool_timeout_returns_json(monkeypatch):
    manager = MCPManager()

    async def slow(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(manager, "_with_session", slow)
    monkeypatch.setattr("app.agent.mcp_client.settings.mcp_timeout_seconds", 0.05)
    payload = json.loads(await manager.call_tool(FakeServer(), "echo", {}))
    assert payload["ok"] is False
    assert payload["error_type"] == "TimeoutError"
    assert "超时" in payload["error"]


async def test_health_reports_tools_and_errors(monkeypatch):
    manager = MCPManager()

    async def ok_list(server):
        return [_tool("a"), _tool("b")]

    monkeypatch.setattr(manager, "_list_all", ok_list)
    health = await manager.health(FakeServer())
    assert health["ok"] is True
    assert health["tool_count"] == 2

    async def broken_list(server):
        raise RuntimeError("boom")

    monkeypatch.setattr(manager, "_list_all", broken_list)
    manager.invalidate()
    health = await manager.health(FakeServer())
    assert health["ok"] is False
    assert "boom" in health["error"]
