from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext, ToolRegistry, build_builtin_tools
from app.core.logging import get_logger
from app.core.tokens import count_tokens
from app.db.models import AgentRun, AgentStep, Message, Thread, Workspace
from app.prompts.rag import (
    DEFAULT_SYSTEM_PROMPT,
    MULTI_AGENT_INSTRUCTIONS,
    RESEARCH_WORKER_INSTRUCTIONS,
    REVIEW_INSTRUCTIONS,
    WEB_WORKER_INSTRUCTIONS,
)
from app.providers.base import ChatMessage
from app.providers.registry import build_llm
from app.services.provider_service import resolve_provider_configs
from app.services.retrieval import retrieve

logger = get_logger(__name__)

SUPERVISOR_MAX_ROUNDS = 4
WORKER_MAX_STEPS = 4
FINAL_CHUNK = 40
MAX_CITATIONS = 40
TOOL_OUTPUT = 6000
LLM_TIMEOUT_SECONDS = 90.0

AGENTS = [
    {"name": "supervisor", "label": "调度 Agent", "description": "拆解问题、委派子任务、综合答案"},
    {"name": "researcher", "label": "资料研究员", "description": "检索工作区、读取文档、产出带来源的结论"},
    {"name": "web", "label": "网页调查员", "description": "抓取公开网页并提炼与问题相关的信息"},
    {"name": "reviewer", "label": "审稿 Agent", "description": "检查引用是否支撑答案并给出修订"},
]

DELEGATION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "delegate_research",
            "description": "把内部知识库研究任务委派给资料研究员。资料研究员会检索、读取文档并返回带来源编号的结论。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {
                        "type": "string",
                        "description": "具体、可独立完成的研究问题，例如“退款政策的时限和条件是什么”",
                    }
                },
                "required": ["task"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delegate_web",
            "description": "把网页调查任务委派给网页调查员。需要提供公网 http/https URL 和要回答的问题。",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "要抓取的公网 URL"},
                    "question": {"type": "string", "description": "希望从该页面回答的问题"},
                },
                "required": ["url", "question"],
            },
        },
    },
]


def _sse(event: str, data: Any) -> dict[str, Any]:
    return {"event": event, "data": data}


def _json_safe(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except Exception:  # noqa: BLE001
        return str(value)


def _add_step(
    db: AsyncSession,
    run: AgentRun,
    state: dict[str, int],
    step_type: str,
    name: str,
    payload: Any,
    output: Any,
) -> None:
    db.add(
        AgentStep(
            run_id=run.id,
            step_index=state["index"],
            step_type=step_type,
            name=name[:128],
            payload=_json_safe(payload),
            output=_json_safe(output),
        )
    )
    state["index"] += 1


class _CitationStore:
    """跨子 Agent 共享引用编号，保证 source_id 稳定且不重复。"""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self._by_key: dict[tuple[Any, ...], dict[str, Any]] = {}

    def add_hits(self, hits: list[Any]) -> list[dict[str, Any]]:
        annotated: list[dict[str, Any]] = []
        for hit in hits:
            payload = hit.payload or {}
            key = (
                str(payload.get("document_id", "")),
                int(payload.get("chunk_index", 0)),
                payload.get("page"),
            )
            item = self._by_key.get(key)
            if item is None:
                if len(self.items) >= MAX_CITATIONS:
                    break
                item = {
                    "source_id": len(self.items) + 1,
                    "document_id": str(payload.get("document_id", "")),
                    "title": str(payload.get("title", "未命名文档")),
                    "chunk_index": int(payload.get("chunk_index", 0)),
                    "page": payload.get("page"),
                    "section": payload.get("section"),
                    "score": round(float(hit.score), 4),
                }
                self.items.append(item)
                self._by_key[key] = item
            annotated.append({**item, "excerpt": hit.text.strip()})
        return annotated

    def public(self) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in item.items() if key != "excerpt"}
            for item in self.items
        ]


@dataclass
class _Usage:
    """汇总调度者与所有子 Agent 的 token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0

    def add(self, result: Any) -> None:
        self.calls += 1
        self.prompt_tokens += int(getattr(result, "prompt_tokens", 0) or 0)
        self.completion_tokens += int(getattr(result, "completion_tokens", 0) or 0)


@dataclass
class _WorkerResult:
    answer: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _WorkerJob:
    call: Any
    agent: str
    task: str
    cache_key: str
    payload: dict[str, Any]
    box: dict[str, _WorkerResult] = field(default_factory=dict)


async def _chat_tools(
    llm: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    usage: _Usage,
) -> Any:
    async with asyncio.timeout(LLM_TIMEOUT_SECONDS):
        result = await llm.chat_tools(messages, tools)
    usage.add(result)
    return result


def _llm_with_model(configs: dict[str, Any], model: str) -> Any:
    """按工作区覆盖的模型名重建 LLM，Provider 与密钥保持继承。"""

    config = dict(configs["llm"])
    if model:
        config["model"] = model
    return build_llm(config)


def _format_worker_output(result: _WorkerResult, max_chars: int = TOOL_OUTPUT) -> str:
    parts = [f"子 Agent 结论：\n{result.answer or '（无结论）'}"]
    if result.citations:
        parts.append("参考片段（引用时使用下列固定编号）：")
        for citation in result.citations:
            header = f"[来源 {citation['source_id']}] 《{citation.get('title', '未命名文档')}》"
            if citation.get("page"):
                header += f" 第 {citation['page']} 页"
            parts.append(f"{header}\n{(citation.get('excerpt') or '')[:700]}")
    return "\n\n".join(parts)[:max_chars]


async def _run_worker(
    db: AsyncSession,
    *,
    llm: Any,
    workspace: Workspace,
    user_id: str,
    agent: str,
    task: str,
    store: _CitationStore,
    registry: ToolRegistry,
    usage: _Usage,
    db_lock: asyncio.Lock,
    max_steps: int,
    result_box: dict[str, _WorkerResult],
) -> AsyncIterator[dict[str, Any]]:
    allowed = {
        "researcher": {
            "search_workspace_documents",
            "read_document",
            "list_workspace_documents",
        },
        "web": {"fetch_url"},
    }[agent]
    specs = [
        spec for spec in registry.specs() if spec["function"]["name"] in allowed
    ]
    system_prompt = (
        RESEARCH_WORKER_INSTRUCTIONS if agent == "researcher" else WEB_WORKER_INSTRUCTIONS
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": task},
    ]

    answer = ""
    local_citations: list[dict[str, Any]] = []
    steps: list[dict[str, Any]] = []
    try:
        for _ in range(max_steps):
            result = await _chat_tools(llm, messages, specs, usage)
            if not result.tool_calls:
                answer = result.content or ""
                break
            messages.append(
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
            for call in result.tool_calls:
                arguments = call.arguments or {}
                # 同一个 AsyncSession 不能被并发使用；DB 操作串行，LLM 调用仍并行。
                async with db_lock:
                    if call.name == "search_workspace_documents":
                        query = str(arguments.get("query") or task)
                        try:
                            top_n = int(arguments.get("top_n") or 5)
                        except (TypeError, ValueError):
                            top_n = 5
                        hits, _ = await retrieve(
                            db, workspace, query, top_n=max(1, min(top_n, 8))
                        )
                        annotated = store.add_hits(hits)
                        local_citations.extend(annotated)
                        output = json.dumps(
                            [
                                {
                                    **{k: v for k, v in item.items() if k != "excerpt"},
                                    "text": (item.get("excerpt") or "")[:1200],
                                }
                                for item in annotated
                            ],
                            ensure_ascii=False,
                        )[:TOOL_OUTPUT]
                    else:
                        output = await registry.execute(call.name, arguments)

                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": output}
                )
                steps.append(
                    {
                        "name": f"{agent}:{call.name}",
                        "arguments": _json_safe(arguments),
                        "output": output[:4000],
                    }
                )
                yield _sse(
                    "tool",
                    {
                        "agent": agent,
                        "step": len(steps),
                        "name": call.name,
                        "arguments": _json_safe(arguments),
                        "observation": output[:1500],
                    },
                )
                yield _sse(
                    "agent",
                    {
                        "agent": agent,
                        "status": "progress",
                        "detail": f"{call.name} 完成，继续分析",
                    },
                )
    except TimeoutError:
        logger.warning("%s worker timed out after %.0fs", agent, LLM_TIMEOUT_SECONDS)
        answer = f"子 Agent 执行超时（>{LLM_TIMEOUT_SECONDS:.0f}s）"
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s worker failed: %s", agent, exc)
        answer = f"子 Agent 执行失败：{exc}"

    result_box["result"] = _WorkerResult(
        answer=answer.strip(), citations=local_citations, steps=steps
    )
    yield _sse(
        "agent",
        {
            "agent": agent,
            "status": "completed",
            "detail": (answer.strip() or "（无结论）")[:300],
        },
    )


async def _run_jobs(
    jobs: list[_WorkerJob],
    *,
    db: AsyncSession,
    db_lock: asyncio.Lock,
    llm: Any,
    workspace: Workspace,
    user_id: str,
    store: _CitationStore,
    registry: ToolRegistry,
    usage: _Usage,
    max_steps: int,
) -> AsyncIterator[dict[str, Any]]:
    """并发跑多个子 Agent，并把它们的事件汇入同一个 SSE 流。"""

    queue: asyncio.Queue[Any] = asyncio.Queue()
    marker = object()

    async def pump(job: _WorkerJob) -> None:
        try:
            async for event in _run_worker(
                db,
                llm=llm,
                workspace=workspace,
                user_id=user_id,
                agent=job.agent,
                task=job.task,
                store=store,
                registry=registry,
                usage=usage,
                db_lock=db_lock,
                max_steps=max_steps,
                result_box=job.box,
            ):
                await queue.put(event)
        finally:
            await queue.put(marker)

    tasks = [asyncio.create_task(pump(job)) for job in jobs]
    pending = len(tasks)
    while pending:
        event = await queue.get()
        if event is marker:
            pending -= 1
            continue
        yield event
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logger.warning("worker task crashed: %s", result)


async def _review_answer(
    llm: Any,
    *,
    query: str,
    answer: str,
    store: _CitationStore,
    usage: _Usage,
) -> dict[str, Any]:
    sources = "\n\n".join(
        f"[来源 {item['source_id']}] 《{item.get('title', '未命名文档')}》\n"
        f"{(item.get('excerpt') or '')[:800]}"
        for item in store.items[:8]
    )
    messages = [
        ChatMessage(role="system", content=REVIEW_INSTRUCTIONS),
        ChatMessage(
            role="user",
            content=f"问题：{query}\n\n参考片段：\n{sources or '（无）'}\n\n草稿：\n{answer}",
        ),
    ]
    try:
        async with asyncio.timeout(LLM_TIMEOUT_SECONDS):
            result = await llm.chat(messages, temperature=0, max_tokens=800)
        usage.add(result)
        match = re.search(r"\{.*\}", result.content, flags=re.S)
        if not match:
            raise ValueError("审稿模型没有返回 JSON")
        data = json.loads(match.group(0))
        verdict = "revise" if data.get("verdict") == "revise" else "pass"
        revised = str(data.get("answer") or "").strip() if verdict == "revise" else ""
        return {
            "verdict": verdict,
            "issue": str(data.get("issue") or "")[:200],
            "answer": revised,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "verdict": "pass",
            "issue": f"审稿失败，保留原答案: {exc}"[:200],
            "answer": "",
        }


async def stream_multi_agent(
    db: AsyncSession,
    *,
    workspace: Workspace,
    thread: Thread,
    user_id: str,
    query: str,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    configs = await resolve_provider_configs(db, workspace.id)
    supervisor_llm = _llm_with_model(configs, workspace.agent_supervisor_model)
    worker_llm = _llm_with_model(configs, workspace.agent_worker_model)
    max_rounds = min(8, max(1, workspace.agent_max_rounds))
    max_steps = min(8, max(1, workspace.agent_max_steps))

    run = AgentRun(
        workspace_id=workspace.id,
        thread_id=thread.id,
        user_id=user_id,
        query=query,
        mode="multi",
        status="running",
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    store = _CitationStore()
    usage = _Usage()
    state = {"index": 0}
    db_lock = asyncio.Lock()
    delegation_cache: dict[str, str] = {}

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
            logger.warning("multi-agent memory retrieval failed: %s", exc)

    yield _sse(
        "meta",
        {
            "mode": "multi",
            "model": getattr(supervisor_llm, "model", ""),
            "run_id": run.id,
            "agents": AGENTS,
            "citations": [],
            "memory_count": memory_count,
        },
    )

    registry = ToolRegistry(ToolContext(db=db, workspace=workspace, user_id=user_id))
    build_builtin_tools(registry)

    base_prompt = workspace.system_prompt or DEFAULT_SYSTEM_PROMPT
    system_content = f"{base_prompt}\n\n{MULTI_AGENT_INSTRUCTIONS}"
    if memory_context:
        system_content += f"\n\n{memory_context}"
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": query},
    ]

    final_answer = ""
    status = "completed"
    error: str | None = None

    try:
        yield _sse(
            "agent",
            {
                "agent": "supervisor",
                "status": "working",
                "detail": "正在拆解问题并决定委派对象",
            },
        )

        result = None
        for round_index in range(max_rounds):
            if round_index:
                yield _sse(
                    "agent",
                    {
                        "agent": "supervisor",
                        "status": "working",
                        "detail": f"第 {round_index + 1} 轮：整合子 Agent 结果",
                    },
                )
            result = await _chat_tools(
                supervisor_llm, messages, DELEGATION_TOOLS, usage
            )
            if not result.tool_calls:
                final_answer = result.content or ""
                break

            messages.append(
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

            outputs: dict[str, str] = {}
            jobs: list[_WorkerJob] = []

            for call in result.tool_calls:
                arguments = call.arguments or {}
                if call.name == "delegate_research":
                    task = str(
                        arguments.get("task") or arguments.get("query") or ""
                    ).strip()
                    if not task:
                        outputs[call.id] = json.dumps(
                            {"error": "delegate_research requires a task"},
                            ensure_ascii=False,
                        )
                        continue
                    cache_key = f"research:{task}"
                    cached = delegation_cache.get(cache_key)
                    if cached is not None:
                        outputs[call.id] = cached
                        _add_step(
                            db,
                            run,
                            state,
                            "delegation",
                            "researcher",
                            {"task": task, "cached": True},
                            {"cached": True},
                        )
                        yield _sse(
                            "agent",
                            {
                                "agent": "researcher",
                                "status": "completed",
                                "detail": "复用上一次相同委派的结果",
                            },
                        )
                        continue
                    jobs.append(
                        _WorkerJob(
                            call=call,
                            agent="researcher",
                            task=task,
                            cache_key=cache_key,
                            payload={"task": task},
                        )
                    )
                elif call.name == "delegate_web":
                    url = str(arguments.get("url") or "").strip()
                    question = str(arguments.get("question") or "").strip()
                    if not url or not question:
                        outputs[call.id] = json.dumps(
                            {"error": "delegate_web requires url and question"},
                            ensure_ascii=False,
                        )
                        continue
                    if not workspace.agent_web_enabled:
                        outputs[call.id] = json.dumps(
                            {"error": "当前工作区已禁用网页采集"},
                            ensure_ascii=False,
                        )
                        _add_step(
                            db,
                            run,
                            state,
                            "delegation",
                            "web",
                            {"url": url, "question": question, "disabled": True},
                            {"error": "agent_web_enabled=false"},
                        )
                        continue
                    cache_key = f"web:{url}\n{question}"
                    cached = delegation_cache.get(cache_key)
                    if cached is not None:
                        outputs[call.id] = cached
                        _add_step(
                            db,
                            run,
                            state,
                            "delegation",
                            "web",
                            {"url": url, "question": question, "cached": True},
                            {"cached": True},
                        )
                        yield _sse(
                            "agent",
                            {
                                "agent": "web",
                                "status": "completed",
                                "detail": "复用上一次相同委派的结果",
                            },
                        )
                        continue
                    jobs.append(
                        _WorkerJob(
                            call=call,
                            agent="web",
                            task=f"问题：{question}\nURL：{url}",
                            cache_key=cache_key,
                            payload={"url": url, "question": question},
                        )
                    )
                else:
                    outputs[call.id] = json.dumps(
                        {"error": f"unknown delegation tool: {call.name}"},
                        ensure_ascii=False,
                    )

            for job in jobs:
                yield _sse(
                    "agent",
                    {
                        "agent": job.agent,
                        "status": "working",
                        "detail": job.task[:300],
                    },
                )

            if jobs:
                async for event in _run_jobs(
                    jobs,
                    db=db,
                    db_lock=db_lock,
                    llm=worker_llm,
                    workspace=workspace,
                    user_id=user_id,
                    store=store,
                    registry=registry,
                    usage=usage,
                    max_steps=max_steps,
                ):
                    yield event

            for job in jobs:
                worker_result = job.box.get("result") or _WorkerResult(
                    answer="子 Agent 未返回结果"
                )
                for step in worker_result.steps:
                    _add_step(
                        db,
                        run,
                        state,
                        "tool_call",
                        step["name"],
                        step["arguments"],
                        step["output"],
                    )
                output = _format_worker_output(worker_result)
                delegation_cache[job.cache_key] = output
                _add_step(
                    db,
                    run,
                    state,
                    "delegation",
                    job.agent,
                    job.payload,
                    {"answer": worker_result.answer, "citations": store.public()},
                )
                outputs[job.call.id] = output

            for call in result.tool_calls:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": outputs.get(call.id)
                        or json.dumps({"error": "delegation failed"}, ensure_ascii=False),
                    }
                )
        else:
            final_answer = (
                (result.content if result else "")
                or f"已达到最大委派轮数（{max_rounds}），未能完成任务。"
            )

        if workspace.agent_review_enabled:
            yield _sse(
                "agent",
                {
                    "agent": "reviewer",
                    "status": "working",
                    "detail": "检查引用是否支撑结论",
                },
            )
            review = await _review_answer(
                supervisor_llm,
                query=query,
                answer=final_answer,
                store=store,
                usage=usage,
            )
            if review["verdict"] == "revise" and review["answer"]:
                final_answer = review["answer"]
            _add_step(
                db,
                run,
                state,
                "review",
                "reviewer",
                {"query": query},
                review,
            )
            yield _sse(
                "agent",
                {
                    "agent": "reviewer",
                    "status": "completed",
                    "detail": review["issue"]
                    or ("已修订答案" if review["verdict"] == "revise" else "审稿通过"),
                },
            )

        _add_step(
            db,
            run,
            state,
            "synthesis",
            "supervisor",
            {"query": query},
            {"answer": final_answer},
        )
        yield _sse(
            "agent",
            {
                "agent": "supervisor",
                "status": "completed",
                "detail": "已综合子 Agent 结果",
            },
        )
        await db.commit()
    except NotImplementedError:
        fallback = ChatMessage(
            role="user",
            content=f"{query}\n\n（当前模型不支持工具调用，请直接基于已有信息回答。）",
        )
        try:
            async with asyncio.timeout(LLM_TIMEOUT_SECONDS):
                llm_result = await supervisor_llm.chat(
                    [ChatMessage(role="system", content=system_content), fallback]
                )
            usage.add(llm_result)
            final_answer = llm_result.content
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            error = str(exc)
            final_answer = f"模型调用失败：{exc}"
    except TimeoutError:
        logger.warning("multi-agent supervisor timed out")
        status = "failed"
        error = f"模型调用超时（>{LLM_TIMEOUT_SECONDS:.0f}s）"
        final_answer = "多 Agent 执行超时，请稍后重试或改用 query 模式。"
    except Exception as exc:  # noqa: BLE001
        logger.exception("multi-agent loop failed")
        status = "failed"
        error = str(exc)
        final_answer = f"多 Agent 执行失败：{exc}"

    citations = store.public()
    run.status = status
    run.final_answer = final_answer
    run.error = error
    latency_ms = int((time.perf_counter() - started) * 1000)
    completion_tokens = usage.completion_tokens or count_tokens(final_answer)

    db.add(
        Message(
            thread_id=thread.id,
            role="user",
            content=query,
            mode="multi",
        )
    )
    assistant = Message(
        thread_id=thread.id,
        role="assistant",
        content=final_answer,
        mode="multi",
        model=getattr(supervisor_llm, "model", ""),
        citations=citations,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=completion_tokens,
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
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": completion_tokens,
                "calls": usage.calls,
                "latency_ms": latency_ms,
            },
        },
    )
