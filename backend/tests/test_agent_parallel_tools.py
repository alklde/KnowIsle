from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.agent.tools import Tool, ToolRegistry
from app.providers.base import ToolCall
from app.services.agent_service import run_tool_calls


async def test_tool_calls_run_concurrently_and_keep_model_order() -> None:
    barrier = asyncio.Barrier(2)
    registry = ToolRegistry(SimpleNamespace())  # type: ignore[arg-type]

    async def handler(tag: str) -> str:
        await barrier.wait()
        return f"done:{tag}"

    registry.register(Tool("alpha", "", {}, handler))
    registry.register(Tool("beta", "", {}, handler))
    calls = [ToolCall("call-1", "alpha", {"tag": "one"}), ToolCall("call-2", "beta", {"tag": "two"})]

    seen: dict[int, str] = {}

    async def collect() -> None:
        async for index, _call, output in run_tool_calls(registry, calls, asyncio.Lock()):
            seen[index] = output

    await asyncio.wait_for(collect(), timeout=2)
    assert seen == {0: "done:one", 1: "done:two"}


async def test_unknown_tool_does_not_abort_other_calls() -> None:
    registry = ToolRegistry(SimpleNamespace())  # type: ignore[arg-type]

    async def handler(tag: str) -> str:
        return tag

    registry.register(Tool("ok", "", {}, handler))
    calls = [ToolCall("c1", "nope", {}), ToolCall("c2", "ok", {"tag": "value"})]
    outputs = {}

    async for index, _call, output in run_tool_calls(registry, calls, asyncio.Lock()):
        outputs[index] = output

    assert "unknown tool" in outputs[0]
    assert outputs[1] == "value"
