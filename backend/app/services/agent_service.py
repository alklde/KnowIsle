from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.mcp_client import McpTool, mcp_manager
from app.agent.tools import Tool, ToolContext, ToolRegistry, build_builtin_tools
from app.core.logging import get_logger
from app.core.tokens import count_tokens
from app.db.models import AgentRun, AgentStep, McpServer, Message, Thread, Workspace
from app.prompts.rag import AGENT_INSTRUCTIONS, DEFAULT_SYSTEM_PROMPT
from app.providers.base import ChatMessage
from app.providers.registry import build_llm
from app.services.provider_service import resolve_provider_configs
from app.services.retrieval import retrieve

logger = get_logger(__name__)

MAX_STEPS = 8
FINAL_CHUNK = 40
# 这些工具会访问同一个 AsyncSession，必须串行；网络类工具可以并行。
DB_TOOLS = {"search_workspace_documents", "read_document", "list_workspace_documents"}


def _sse(event: str, data: Any) -> dict[str, Any]:
    return {"event": event, "data": data}


def _json_safe(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except Exception:  # noqa: BLE001
        return str(value)


async def run_tool_calls(
    registry: ToolRegistry,
    calls: list[Any],
    db_lock: asyncio.Lock,
) -> AsyncIterator[tuple[int, Any, str]]:
    """并发执行同一轮的多个工具调用，按完成顺序产出结果。

    返回的索引对应该调用在模型输出中的位置，调用方据此保持 tool 消息顺序。
    """

    async def execute(call: Any) -> str:
        if call.name in DB_TOOLS:
            async with db_lock:
                return await registry.execute(call.name, call.arguments)
        return await registry.execute(call.name, call.arguments)

    tasks = {
        asyncio.create_task(execute(call)): index
        for index, call in enumerate(calls)
    }
    pending = set(tasks)
    while pending:
        done, pending = await asyncio.wait(
            pending, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            index = tasks[task]
            yield index, calls[index], task.result()


async def _register_mcp_tools(
    registry: ToolRegistry, servers: list[McpServer]
) -> list[str]:
    registered: list[str] = []
    for server in servers:
        tools = await mcp_manager.list_tools(server)
        for tool in tools:
            qualified = f"mcp__{server.name}__{tool.name}"
            mcp_tool = McpTool(
                server_name=server.name,
                name=tool.name,
                description=tool.description,
                input_schema=tool.input_schema,
            )

            async def handler(_server=server, _name=mcp_tool.name, **kwargs):
                return await mcp_manager.call_tool(_server, _name, kwargs)

            registry.register(
                Tool(
                    name=qualified,
                    description=f"[MCP:{server.name}] {tool.description}",
                    parameters=tool.input_schema or {"type": "object", "properties": {}},
                    handler=handler,
                )
            )
            registered.append(qualified)
    return registered


async def stream_agent(
    db: AsyncSession,
    *,
    workspace: Workspace,
    thread: Thread,
    user_id: str,
    query: str,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    configs = await resolve_provider_configs(db, workspace.id)
    llm = build_llm(configs["llm"])

    registry = ToolRegistry(ToolContext(db=db, workspace=workspace, user_id=user_id))
    build_builtin_tools(registry)

    servers_result = await db.execute(select(McpServer).where(McpServer.enabled.is_(True)))
    mcp_names: list[str] = []
    try:
        mcp_names = await _register_mcp_tools(registry, list(servers_result.scalars()))
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to register MCP tools: %s", exc)

    context = ""
    citations: list[dict[str, Any]] = []
    try:
        hits, _ = await retrieve(db, workspace, query, top_n=workspace.top_n)
        from app.services.chat import build_context

        context, citations = build_context(hits, workspace.max_context_tokens)
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent pre-retrieval failed: %s", exc)

    memory_context = ""
    memory_count = 0
    if workspace.memory_enabled:
        try:
            from app.services import memory_service

            memories = await memory_service.search_memories(
                db, workspace=workspace, user_id=user_id, query=query
            )
            memory_context = memory_service.build_memory_context(memories)
            memory_count = len(memories)
        except Exception as exc:  # noqa: BLE001
            logger.warning("agent memory retrieval failed: %s", exc)

    run = AgentRun(
        workspace_id=workspace.id,
        thread_id=thread.id,
        user_id=user_id,
        query=query,
        mode="agent",
        status="running",
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    yield _sse(
        "meta",
        {
            "mode": "agent",
            "model": getattr(llm, "model", ""),
            "tools": registry.names(),
            "mcp_tools": mcp_names,
            "citations": citations,
            "run_id": run.id,
            "memory_count": memory_count,
        },
    )

    system_prompt = workspace.system_prompt or DEFAULT_SYSTEM_PROMPT
    system_content = f"{system_prompt}\n\n{AGENT_INSTRUCTIONS}"
    if memory_context:
        system_content += f"\n\n{memory_context}"
    if context:
        system_content += f"\n\n以下是预检索到的参考资料，可作为回答依据：\n\n{context}"

    tool_messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": query},
    ]

    final_answer = ""
    step_index = 0
    status = "completed"
    error: str | None = None

    db_lock = asyncio.Lock()
    try:
        tools_specs = registry.specs()
        result = None
        for _ in range(MAX_STEPS):
            result = await llm.chat_tools(tool_messages, tools_specs)
            if not result.tool_calls:
                final_answer = result.content or ""
                break

            tool_messages.append(
                {
                    "role": "assistant",
                    "content": result.content or None,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": json.dumps(call.arguments, ensure_ascii=False),
                            },
                        }
                        for call in result.tool_calls
                    ],
                }
            )

            outputs = [""] * len(result.tool_calls)
            async for index, call, output in run_tool_calls(
                registry, result.tool_calls, db_lock
            ):
                outputs[index] = output
                step_index += 1
                db.add(
                    AgentStep(
                        run_id=run.id,
                        step_index=step_index,
                        step_type="tool_call",
                        name=call.name,
                        payload=_json_safe(call.arguments),
                        output=_json_safe(output),
                    )
                )
                yield _sse(
                    "tool",
                    {
                        "step": step_index,
                        "name": call.name,
                        "arguments": _json_safe(call.arguments),
                        "observation": output[:1500],
                    },
                )
            for call, output in zip(result.tool_calls, outputs, strict=True):
                tool_messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": output}
                )
        else:
            final_answer = (
                (result.content if result else "")
                or f"已达到最大工具调用步数（{MAX_STEPS}），未能得出结论。"
            )
        await db.commit()
    except NotImplementedError:
        status = "completed"
        fallback = ChatMessage(
            role="user",
            content=query if not context else f"参考资料：\n{context}\n\n问题：{query}",
        )
        try:
            llm_result = await llm.chat(
                [ChatMessage(role="system", content=system_content), fallback]
            )
            final_answer = llm_result.content
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            error = str(exc)
            final_answer = f"模型调用失败：{exc}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("agent loop failed")
        status = "failed"
        error = str(exc)
        final_answer = f"Agent 执行失败：{exc}"

    run.status = status
    run.final_answer = final_answer
    run.error = error
    latency_ms = int((time.perf_counter() - started) * 1000)
    answer_message = Message(
        thread_id=thread.id,
        role="user",
        content=query,
        mode="agent",
    )
    db.add(answer_message)
    assistant = Message(
        thread_id=thread.id,
        role="assistant",
        content=final_answer,
        mode="agent",
        model=getattr(llm, "model", ""),
        citations=citations,
        prompt_tokens=0,
        completion_tokens=count_tokens(final_answer),
        latency_ms=latency_ms,
    )
    db.add(assistant)
    if thread.title in {"", "新对话", "New chat"}:
        thread.title = query.strip()[:60] or "新对话"
    thread.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(assistant)

    for start in range(0, len(final_answer), FINAL_CHUNK):
        yield _sse("token", {"delta": final_answer[start : start + FINAL_CHUNK]})
    yield _sse("citations", citations)
    yield _sse(
        "done",
        {
            "message_id": assistant.id,
            "run_id": run.id,
            "usage": {
                "completion_tokens": count_tokens(final_answer),
                "latency_ms": latency_ms,
            },
        },
    )
