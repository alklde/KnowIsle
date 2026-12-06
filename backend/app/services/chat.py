from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.metrics import LLM_TOKENS, RAG_HITS
from app.core.tokens import count_tokens, truncate_tokens
from app.db.models import Document, Message, Thread, Workspace
from app.parsers.loader import parse_file
from app.prompts.rag import (
    CHAT_INSTRUCTIONS,
    DEFAULT_SYSTEM_PROMPT,
    QUERY_INSTRUCTIONS,
)
from app.providers.base import ChatMessage, SearchHit
from app.providers.registry import build_llm
from app.schemas.schemas import ChatRequest, Citation
from app.services.chat_images import load_images_for_llm
from app.services.retrieval import retrieve

logger = get_logger(__name__)

MAX_ATTACHMENT_CHARS = 8000
MAX_TOTAL_ATTACHMENT_CHARS = 16000


def _hit_citation(hit: SearchHit, source_id: int) -> Citation:
    payload = hit.payload
    return Citation(
        source_id=source_id,
        document_id=str(payload.get("document_id", "")),
        title=str(payload.get("title", "未命名文档")),
        chunk_index=int(payload.get("chunk_index", 0)),
        page=payload.get("page"),
        section=payload.get("section"),
        score=round(float(hit.score), 4),
    )


def build_context(
    hits: list[SearchHit], max_tokens: int
) -> tuple[str, list[dict[str, Any]]]:
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    used = 0
    for source_id, hit in enumerate(hits, start=1):
        text = hit.text.strip()
        if not text:
            continue
        header = f"[来源 {source_id}] 《{hit.payload.get('title', '未命名文档')}》"
        if hit.payload.get("page"):
            header += f" 第 {hit.payload['page']} 页"
        block = f"{header}\n{text}"
        tokens = count_tokens(block)
        if parts and used + tokens > max_tokens:
            break
        if not parts and tokens > max_tokens:
            block = truncate_tokens(block, max_tokens)
            tokens = count_tokens(block)
        parts.append(block)
        citations.append(_hit_citation(hit, source_id).model_dump())
        used += tokens
    return "\n\n".join(parts), citations


async def load_attachment_texts(
    db: AsyncSession, document_ids: list[str], user_id: str
) -> tuple[str, list[dict[str, Any]]]:
    if not document_ids:
        return "", []
    result = await db.execute(
        select(Document).where(
            Document.id.in_(document_ids), Document.uploaded_by == user_id
        )
    )
    documents = list(result.scalars())
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    total = 0
    for idx, document in enumerate(documents, start=1):
        path = Path(document.storage_path)
        text = ""
        if path.exists():
            try:
                parsed = await parse_file(path, document.filename, document.mime)
                text = parsed.text
            except Exception as exc:  # noqa: BLE001
                logger.warning("failed to parse attachment %s: %s", document.id, exc)
        if not text:
            continue
        text = text[:MAX_ATTACHMENT_CHARS]
        block = f"[附件 {idx}] 《{document.title}》\n{text}"
        if total + len(block) > MAX_TOTAL_ATTACHMENT_CHARS:
            break
        parts.append(block)
        total += len(block)
        citations.append(
            Citation(
                source_id=idx,
                document_id=document.id,
                title=document.title,
                chunk_index=0,
            ).model_dump()
        )
    return "\n\n".join(parts), citations


async def load_history(
    db: AsyncSession, thread_id: str, max_tokens: int
) -> list[ChatMessage]:
    result = await db.execute(
        select(Message)
        .where(Message.thread_id == thread_id)
        .order_by(Message.created_at.desc())
        .limit(40)
    )
    messages = list(result.scalars())
    chosen: list[ChatMessage] = []
    used = 0
    for message in messages:
        if message.role not in {"user", "assistant"}:
            continue
        text = truncate_tokens(message.content, max(64, max_tokens // 2))
        tokens = count_tokens(text)
        if chosen and used + tokens > max_tokens:
            break
        chosen.append(ChatMessage(role=message.role, content=text))
        used += tokens
    chosen.reverse()
    return chosen


def build_messages(
    workspace: Workspace,
    *,
    mode: str,
    context: str,
    history: list[ChatMessage],
    question: str,
    system_prompt: str | None = None,
    memory: str = "",
    images: list[dict] | None = None,
) -> list[ChatMessage]:
    base_prompt = system_prompt or workspace.system_prompt or DEFAULT_SYSTEM_PROMPT
    instructions = QUERY_INSTRUCTIONS if mode == "query" else CHAT_INSTRUCTIONS
    messages: list[ChatMessage] = [
        ChatMessage(role="system", content=f"{base_prompt}\n\n{instructions}")
    ]
    if memory:
        messages.append(ChatMessage(role="system", content=memory))
    if context:
        messages.append(
            ChatMessage(
                role="system",
                content=f"以下是可用的参考资料：\n\n{context}",
            )
        )
    messages.extend(history)
    if images:
        blocks: list[dict[str, Any]] = [{"type": "text", "text": question}]
        for image in images:
            blocks.append(
                {"type": "image_url", "image_url": {"url": image["data_url"]}}
            )
        messages.append(ChatMessage(role="user", content=blocks))
    else:
        messages.append(ChatMessage(role="user", content=question))
    return messages


def _sse(event: str, data: Any) -> dict[str, Any]:
    return {"event": event, "data": data}


async def stream_chat(
    db: AsyncSession,
    *,
    workspace: Workspace,
    thread: Thread,
    user_id: str,
    request: ChatRequest,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    mode = (
        request.mode
        if request.mode in {"query", "chat", "agent", "multi"}
        else workspace.chat_mode
    )
    if request.images and mode not in {"query", "chat"}:
        yield _sse("error", {"detail": "图片仅支持 query/chat 模式"})
        return
    if request.images and not settings.llm_vision_enabled:
        yield _sse("error", {"detail": "视觉对话未启用，请设置 LLM_VISION_ENABLED=true"})
        return
    if mode == "multi":
        from app.services.multi_agent_service import stream_multi_agent

        async for event in stream_multi_agent(
            db, workspace=workspace, thread=thread, user_id=user_id, query=request.message
        ):
            yield event
        return
    if mode == "agent":
        from app.services.agent_service import stream_agent

        async for event in stream_agent(
            db, workspace=workspace, thread=thread, user_id=user_id, query=request.message
        ):
            yield event
        return

    history = await load_history(db, thread.id, workspace.history_max_tokens)

    memory_context = ""
    memory_count = 0
    if request.use_memory:
        from app.services import memory_service

        memories = await memory_service.search_memories(
            db, workspace=workspace, user_id=user_id, query=request.message
        )
        memory_context = memory_service.build_memory_context(memories)
        memory_count = len(memories)

    hits: list[SearchHit] = []
    if mode == "query":
        try:
            hits, _ = await retrieve(
                db, workspace, request.message, top_n=request.top_n
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("retrieval failed: %s", exc)

    context, citations = build_context(hits, workspace.max_context_tokens)
    attachment_text, attachment_citations = await load_attachment_texts(
        db, request.attachments, user_id
    )
    if attachment_text:
        context = f"{context}\n\n{attachment_text}".strip()
        offset = len(citations)
        for citation in attachment_citations:
            citation["source_id"] = offset + citation["source_id"]
        citations.extend(attachment_citations)

    images: list[dict] = []
    if request.images:
        try:
            images = await load_images_for_llm(
                db, image_ids=request.images, user_id=user_id
            )
        except HTTPException as exc:
            yield _sse("error", {"detail": str(exc.detail)})
            return

    if mode == "query" and not context and not images:
        answer = "根据现有资料无法确定。请先将相关文档加入当前工作区并完成嵌入，或在对话中附加文档。"
        yield _sse(
            "meta",
            {"mode": mode, "model": "", "citations": [], "memory_count": memory_count},
        )
        yield _sse("token", {"delta": answer})
        message = await _persist_turn(
            db,
            workspace=workspace,
            thread=thread,
            user_id=user_id,
            request=request,
            mode=mode,
            answer=answer,
            citations=[],
            model="",
            prompt_tokens=0,
            completion_tokens=count_tokens(answer),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        yield _sse("citations", [])
        yield _sse("done", {"message_id": message.id, "usage": {}})
        return

    configs = await _configs(db, workspace.id)
    llm = build_llm(configs["llm"])
    messages = build_messages(
        workspace,
        mode=mode,
        context=context,
        history=history,
        question=request.message,
        system_prompt=request.system_prompt,
        memory=memory_context,
        images=images,
    )

    yield _sse(
        "meta",
        {
            "mode": mode,
            "model": getattr(llm, "model", ""),
            "citations": citations,
            "memory_count": memory_count,
        },
    )

    answer_parts: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    model = getattr(llm, "model", "")
    error: str | None = None
    try:
        async for delta in llm.stream(messages):
            if delta.delta:
                answer_parts.append(delta.delta)
                yield _sse("token", {"delta": delta.delta})
            if delta.prompt_tokens:
                prompt_tokens = delta.prompt_tokens
            if delta.completion_tokens:
                completion_tokens = delta.completion_tokens
            if delta.model:
                model = delta.model
    except Exception as exc:  # noqa: BLE001
        logger.exception("llm streaming failed")
        error = str(exc)
        yield _sse("error", {"detail": error})

    answer = "".join(answer_parts).strip()
    if error and not answer:
        answer = f"模型调用失败：{error}"

    if not prompt_tokens:
        prompt_tokens = count_tokens("\n".join(m.text() for m in messages))
    if not completion_tokens:
        completion_tokens = count_tokens(answer)
    LLM_TOKENS.labels(direction="prompt").inc(prompt_tokens)
    LLM_TOKENS.labels(direction="completion").inc(completion_tokens)
    RAG_HITS.observe(len(citations))

    latency_ms = int((time.perf_counter() - started) * 1000)
    message = await _persist_turn(
        db,
        workspace=workspace,
        thread=thread,
        user_id=user_id,
        request=request,
        mode=mode,
        answer=answer,
        citations=citations,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
        image_meta=[
            {key: value for key, value in image.items() if key != "data_url"}
            for image in images
        ],
    )
    yield _sse("citations", citations)
    yield _sse(
        "done",
        {
            "message_id": message.id,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "latency_ms": latency_ms,
            },
        },
    )


async def _configs(db: AsyncSession, workspace_id: str) -> dict:
    from app.services.provider_service import resolve_provider_configs

    return await resolve_provider_configs(db, workspace_id)


async def _persist_turn(
    db: AsyncSession,
    *,
    workspace: Workspace,
    thread: Thread,
    user_id: str,
    request: ChatRequest,
    mode: str,
    answer: str,
    citations: list[dict[str, Any]],
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
    image_meta: list[dict] | None = None,
) -> Message:
    user_message = Message(
        thread_id=thread.id,
        role="user",
        content=request.message,
        mode=mode,
        attachments=request.attachments,
        images=image_meta or [],
    )
    db.add(user_message)
    assistant = Message(
        thread_id=thread.id,
        role="assistant",
        content=answer,
        mode=mode,
        model=model,
        citations=citations,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=latency_ms,
    )
    db.add(assistant)
    if thread.title in {"", "新对话", "New chat"}:
        thread.title = request.message.strip()[:60] or "新对话"
    thread.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(assistant)
    return assistant


async def create_thread(
    db: AsyncSession, *, workspace_id: str, user_id: str, title: str = "新对话"
) -> Thread:
    thread = Thread(workspace_id=workspace_id, user_id=user_id, title=title)
    db.add(thread)
    await db.commit()
    await db.refresh(thread)
    return thread
