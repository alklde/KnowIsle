from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.tokens import count_tokens, truncate_tokens
from app.db.models import Memory, Message, Thread, Workspace
from app.prompts.rag import REFLECT_INSTRUCTIONS
from app.providers.base import ChatMessage, VectorPoint
from app.providers.registry import build_embedding, build_llm, build_vectorstore
from app.services.provider_service import resolve_provider_configs

logger = get_logger(__name__)

MAX_MEMORY_CHARS = 4000
MEMORY_CONTEXT_TOKENS = 600
MAX_REFLECTIONS = 3


def memory_collection(workspace: Workspace) -> str:
    return f"{workspace.vector_collection}_mem"


async def _components(db: AsyncSession, workspace: Workspace):
    configs = await resolve_provider_configs(db, workspace.id)
    embedder = build_embedding(configs["embedding"])
    store = build_vectorstore(configs["vectorstore"])
    return embedder, store


async def add_memory(
    db: AsyncSession,
    *,
    workspace: Workspace,
    user_id: str,
    content: str,
    kind: str = "fact",
    scope: str = "user",
    importance: float = 0.5,
    thread_id: str | None = None,
    source_message_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Memory:
    text = content.strip()[:MAX_MEMORY_CHARS]
    if len(text) < 2:
        raise ValueError("memory content is too short")
    if scope not in {"user", "workspace"}:
        raise ValueError("invalid memory scope")
    if kind not in {"fact", "preference", "reflection"}:
        raise ValueError("invalid memory kind")

    existing = await db.execute(
        select(Memory).where(
            Memory.workspace_id == workspace.id,
            Memory.user_id == user_id,
            Memory.content == text,
        )
    )
    if (duplicate := existing.scalar_one_or_none()) is not None:
        return duplicate

    memory = Memory(
        workspace_id=workspace.id,
        user_id=user_id,
        thread_id=thread_id,
        source_message_id=source_message_id,
        scope=scope,
        kind=kind,
        content=text,
        importance=max(0.0, min(1.0, importance)),
        meta=meta or {},
    )
    db.add(memory)
    await db.flush()

    try:
        embedder, store = await _components(db, workspace)
        vector = await embedder.embed_query(text)
        await store.ensure_collection(memory_collection(workspace), len(vector))
        await store.upsert(
            memory_collection(workspace),
            [
                VectorPoint(
                    id=memory.id,
                    vector=vector,
                    payload={
                        "memory_id": memory.id,
                        "workspace_id": workspace.id,
                        "user_id": user_id,
                        "scope": scope,
                        "kind": kind,
                        "text": text,
                        "importance": memory.importance,
                    },
                )
            ],
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to index memory %s: %s", memory.id, exc)

    await db.commit()
    await db.refresh(memory)
    return memory


async def search_memories(
    db: AsyncSession,
    *,
    workspace: Workspace,
    user_id: str,
    query: str,
    top_n: int | None = None,
    score_threshold: float | None = 0.2,
) -> list[dict[str, Any]]:
    if not workspace.memory_enabled or not query.strip():
        return []
    limit = top_n or workspace.memory_top_n
    try:
        embedder, store = await _components(db, workspace)
        vector = await embedder.embed_query(query)
        hits = await store.search(
            memory_collection(workspace),
            vector,
            top_k=max(limit * 4, limit),
            filters={"workspace_id": workspace.id},
            score_threshold=score_threshold,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory search failed: %s", exc)
        return []
    if not hits:
        return []

    ids = [str(hit.payload.get("memory_id")) for hit in hits if hit.payload.get("memory_id")]
    if not ids:
        return []
    result = await db.execute(
        select(Memory).where(
            Memory.id.in_(ids),
            Memory.workspace_id == workspace.id,
            or_(Memory.user_id == user_id, Memory.scope == "workspace"),
        )
    )
    rows = {memory.id: memory for memory in result.scalars()}
    items: list[dict[str, Any]] = []
    for hit in hits:
        memory = rows.get(str(hit.payload.get("memory_id")))
        if memory is None:
            continue
        items.append(
            {
                "id": memory.id,
                "content": memory.content,
                "kind": memory.kind,
                "scope": memory.scope,
                "importance": memory.importance,
                "score": round(float(hit.score), 4),
            }
        )
        if len(items) >= limit:
            break
    return items


def build_memory_context(memories: list[dict[str, Any]]) -> str:
    if not memories:
        return ""
    labels = {"fact": "事实", "preference": "偏好", "reflection": "反思"}
    lines = ["长期记忆（来自过去对话，不是文档引用；与本次问题无关时忽略）："]
    used = count_tokens(lines[0])
    for memory in memories:
        line = f"- [{labels.get(memory['kind'], memory['kind'])}] {memory['content']}"
        tokens = count_tokens(line)
        if used + tokens > MEMORY_CONTEXT_TOKENS:
            line = truncate_tokens(line, max(64, MEMORY_CONTEXT_TOKENS - used))
            tokens = count_tokens(line)
        lines.append(line)
        used += tokens
        if used >= MEMORY_CONTEXT_TOKENS:
            break
    return "\n".join(lines)


async def list_memories(
    db: AsyncSession, *, workspace: Workspace, user_id: str, kind: str | None = None
) -> list[Memory]:
    statement = select(Memory).where(
        Memory.workspace_id == workspace.id,
        or_(Memory.user_id == user_id, Memory.scope == "workspace"),
    )
    if kind:
        statement = statement.where(Memory.kind == kind)
    statement = statement.order_by(Memory.created_at.desc())
    result = await db.execute(statement)
    return list(result.scalars())


async def delete_memory(
    db: AsyncSession, *, workspace: Workspace, memory: Memory
) -> None:
    try:
        _, store = await _components(db, workspace)
        await store.delete(memory_collection(workspace), {"memory_id": memory.id})
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to delete memory vector %s: %s", memory.id, exc)
    await db.delete(memory)
    await db.commit()


def _parse_reflection(text: str) -> list[dict[str, Any]]:
    match = re.search(r"\[.*\]", text, flags=re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in data[:MAX_REFLECTIONS]:
        if not isinstance(raw, dict):
            continue
        content = str(raw.get("content") or "").strip()
        if len(content) < 4:
            continue
        kind = raw.get("kind") if raw.get("kind") in {"fact", "preference", "reflection"} else "fact"
        try:
            importance = float(raw.get("importance", 0.5))
        except (TypeError, ValueError):
            importance = 0.5
        items.append(
            {
                "content": content[:MAX_MEMORY_CHARS],
                "kind": kind,
                "importance": max(0.0, min(1.0, importance)),
            }
        )
    return items


async def reflect_thread(
    db: AsyncSession,
    *,
    workspace: Workspace,
    thread: Thread,
    user_id: str,
    source_message_id: str | None = None,
) -> list[Memory]:
    """让模型从最近对话中提炼可长期复用的事实/偏好；无新内容时返回空列表。"""

    if not workspace.memory_enabled:
        return []
    result = await db.execute(
        select(Message)
        .where(Message.thread_id == thread.id)
        .order_by(Message.created_at.desc())
        .limit(20)
    )
    messages = list(result.scalars())
    if len(messages) < 2:
        return []
    messages.reverse()
    transcript = "\n".join(
        f"{'用户' if message.role == 'user' else '助手'}：{message.content[:1500]}"
        for message in messages
        if message.role in {"user", "assistant"}
    )
    if not transcript.strip():
        return []

    configs = await resolve_provider_configs(db, workspace.id)
    llm = build_llm(configs["llm"])
    prompt = [
        ChatMessage(role="system", content=REFLECT_INSTRUCTIONS),
        ChatMessage(role="user", content=f"对话记录：\n\n{transcript}"),
    ]
    try:
        response = await llm.chat(prompt, temperature=0, max_tokens=600)
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory reflection failed: %s", exc)
        return []

    created: list[Memory] = []
    for item in _parse_reflection(response.content):
        exists = await db.execute(
            select(Memory.id).where(
                Memory.workspace_id == workspace.id,
                Memory.user_id == user_id,
                Memory.content == item["content"],
            )
        )
        if exists.scalar_one_or_none() is not None:
            continue
        try:
            memory = await add_memory(
                db,
                workspace=workspace,
                user_id=user_id,
                content=item["content"],
                kind=item["kind"],
                importance=item["importance"],
                thread_id=thread.id,
                source_message_id=source_message_id,
                meta={"source": "reflection"},
            )
            created.append(memory)
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to store reflected memory: %s", exc)
    return created
