from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext, ToolRegistry, build_builtin_tools
from app.core.logging import get_logger
from app.db.models import AgentFlow, AgentRun, AgentStep, Message, Thread, Workspace
from app.providers.base import ChatMessage
from app.providers.registry import build_llm
from app.schemas.schemas import FlowRunIn, FlowRunOut, FlowStepOut
from app.services import memory_service
from app.services.chat import build_context
from app.services.provider_service import resolve_provider_configs
from app.services.retrieval import retrieve

logger = get_logger(__name__)

MAX_FLOW_STEPS = 30
MAX_OUTPUT_CHARS = 6000
NODE_TYPES = {"start", "retrieve", "memory", "llm", "tool", "condition", "end"}


def validate_flow(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    if not nodes:
        raise ValueError("流程至少需要一个节点")
    ids = [str(node.get("id") or "") for node in nodes]
    if len(set(ids)) != len(ids):
        raise ValueError("节点 id 不能重复")
    if any(not node_id for node_id in ids):
        raise ValueError("节点 id 不能为空")
    known = set(ids)
    for node in nodes:
        node_type = str(node.get("type") or "")
        if node_type not in NODE_TYPES:
            raise ValueError(f"未知节点类型：{node_type}")
    starts = [n for n in nodes if n.get("type") == "start"]
    ends = [n for n in nodes if n.get("type") == "end"]
    if len(starts) != 1:
        raise ValueError("流程必须且只能有一个 start 节点")
    if len(ends) != 1:
        raise ValueError("流程必须且只能有一个 end 节点")
    for edge in edges:
        if str(edge.get("source")) not in known or str(edge.get("target")) not in known:
            raise ValueError("连线引用了不存在的节点")
        if edge.get("source") == edge.get("target"):
            raise ValueError("节点不能连向自己")


def _render(template: str, state: dict[str, Any]) -> str:
    text = template or ""
    for key in ("question", "context", "last_output", "memory"):
        text = text.replace(f"{{{{{key}}}}}", str(state.get(key) or ""))
    return text


def _next_node(
    node: dict[str, Any],
    edges: list[dict[str, Any]],
    state: dict[str, Any],
) -> str | None:
    outgoing = [edge for edge in edges if str(edge.get("source")) == node["id"]]
    if node.get("type") == "condition":
        want = "true" if state.get("condition_result") else "false"
        for edge in outgoing:
            if str(edge.get("source_handle") or "true").lower() == want:
                return str(edge.get("target"))
        return None
    return str(outgoing[0].get("target")) if outgoing else None


async def run_flow(
    db: AsyncSession,
    *,
    workspace: Workspace,
    flow: AgentFlow,
    user_id: str,
    payload: FlowRunIn,
) -> FlowRunOut:
    nodes: list[dict[str, Any]] = list(flow.nodes or [])
    edges: list[dict[str, Any]] = list(flow.edges or [])
    validate_flow(nodes, edges)
    if not flow.enabled:
        raise ValueError("流程已停用")

    started = time.perf_counter()
    configs = await resolve_provider_configs(db, workspace.id)
    llm = build_llm(configs["llm"])
    registry = ToolRegistry(ToolContext(db=db, workspace=workspace, user_id=user_id))
    build_builtin_tools(registry)

    by_id = {str(node["id"]): node for node in nodes}
    start = next(node for node in nodes if node.get("type") == "start")
    state: dict[str, Any] = {
        "question": payload.question,
        "context": "",
        "last_output": "",
        "memory": "",
        "condition_result": False,
    }
    citations: list[dict[str, Any]] = []
    steps: list[FlowStepOut] = []

    run = AgentRun(
        workspace_id=workspace.id,
        user_id=user_id,
        thread_id=payload.thread_id,
        flow_id=flow.id,
        mode="flow",
        query=payload.question,
        status="running",
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    current: str | None = str(start["id"])
    visited = 0
    answer = ""
    try:
        while current:
            node = by_id.get(current)
            if node is None:
                raise ValueError(f"节点不存在：{current}")
            visited += 1
            if visited > MAX_FLOW_STEPS:
                raise ValueError(f"流程执行超过 {MAX_FLOW_STEPS} 步，可能存在环")

            node_type = str(node.get("type"))
            config = dict(node.get("config") or {})
            title = str(node.get("title") or node_type)
            output = ""

            if node_type == "start":
                output = payload.question
            elif node_type == "retrieve":
                try:
                    top_n = int(config.get("top_n") or workspace.top_n)
                except (TypeError, ValueError):
                    top_n = workspace.top_n
                hits, _ = await retrieve(
                    db, workspace, _render(str(config.get("query") or "{{question}}"), state),
                    top_n=max(1, min(top_n, 20)),
                )
                context, found = build_context(hits, workspace.max_context_tokens)
                state["context"] = context
                citations = found
                output = context[:MAX_OUTPUT_CHARS] if context else "（没有检索到资料）"
            elif node_type == "memory":
                memories = await memory_service.search_memories(
                    db, workspace=workspace, user_id=user_id, query=state["question"]
                )
                state["memory"] = memory_service.build_memory_context(memories)
                output = state["memory"] or "（没有相关记忆）"
            elif node_type == "llm":
                prompt = _render(
                    str(
                        config.get("prompt")
                        or "请只依据以下资料回答问题。\n\n问题：{{question}}\n\n资料：\n{{context}}\n\n记忆：\n{{memory}}"
                    ),
                    state,
                )
                response = await llm.chat(
                    [ChatMessage(role="user", content=prompt)],
                    temperature=float(config.get("temperature", 0.2)),
                    max_tokens=1024,
                )
                output = response.content or ""
            elif node_type == "tool":
                tool_name = str(config.get("tool") or "")
                if not tool_name:
                    raise ValueError(f"节点 {title} 未配置工具")
                raw_arguments = config.get("arguments") or {}
                arguments = {
                    key: _render(value, state) if isinstance(value, str) else value
                    for key, value in raw_arguments.items()
                }
                output = await registry.execute(tool_name, arguments)
            elif node_type == "condition":
                needle = str(config.get("contains") or "")
                haystack = state.get("last_output") or state.get("context") or ""
                state["condition_result"] = bool(needle) and needle in haystack
                output = (
                    f"条件“{needle}”{'成立' if state['condition_result'] else '不成立'}"
                )
            elif node_type == "end":
                state["last_output"] = state["last_output"] or state.get("context", "")
                answer = state["last_output"]
                output = answer

            state["last_output"] = output
            step = FlowStepOut(
                index=len(steps) + 1,
                node_id=node["id"],
                type=node_type,
                title=title,
                output=output[:MAX_OUTPUT_CHARS],
            )
            steps.append(step)
            db.add(
                AgentStep(
                    run_id=run.id,
                    step_index=step.index,
                    step_type=node_type,
                    name=title,
                    payload=config,
                    output=output[:MAX_OUTPUT_CHARS],
                )
            )
            await db.commit()

            if node_type == "end":
                break
            current = _next_node(node, edges, state)
            if current is None:
                raise ValueError(f"节点 {title} 没有可用的后继节点")

        if not answer:
            answer = state.get("last_output") or ""
        run.status = "completed"
        run.final_answer = answer
    except Exception as exc:  # noqa: BLE001
        logger.exception("flow %s failed", flow.id)
        run.status = "failed"
        run.error = str(exc)
        await db.commit()
        raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    run.final_answer = answer
    if payload.thread_id:
        thread = (
            await db.execute(
                select(Thread).where(
                    Thread.id == payload.thread_id,
                    Thread.workspace_id == workspace.id,
                    Thread.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if thread is not None:
            db.add(
                Message(
                    thread_id=thread.id,
                    role="user",
                    content=payload.question,
                    mode="flow",
                )
            )
            db.add(
                Message(
                    thread_id=thread.id,
                    role="assistant",
                    content=answer,
                    mode="flow",
                    model=getattr(llm, "model", ""),
                    citations=citations,
                    latency_ms=latency_ms,
                )
            )
    await db.commit()
    return FlowRunOut(
        run_id=run.id,
        answer=answer,
        citations=citations,
        steps=steps,
        latency_ms=latency_ms,
    )
