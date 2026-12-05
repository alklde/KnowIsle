from __future__ import annotations

import secrets
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import sha256_hex
from app.core.logging import get_logger
from app.core.ratelimit import SlidingWindowLimiter
from app.db.models import Message, Thread, Workspace
from app.providers.registry import build_llm
from app.schemas.schemas import EmbedChatOut
from app.services.chat import build_context, build_messages, load_history
from app.services.provider_service import resolve_provider_configs
from app.services.retrieval import retrieve

logger = get_logger(__name__)

embed_limiter = SlidingWindowLimiter()
EMBED_RATE_LIMIT = 30
EMBED_TITLE = "网页挂件会话"


def generate_key() -> tuple[str, str, str]:
    key = f"ka_embed_{secrets.token_urlsafe(24)}"
    return key, sha256_hex(key), key[-6:]


def snippet_for(base_url: str, key: str) -> str:
    return (
        f'<script src="{base_url.rstrip("/")}/api/v1/embed/widget.js" '
        f'data-key="{key}" defer></script>'
    )


async def workspace_by_key(db: AsyncSession, key: str) -> Workspace | None:
    if not key.startswith("ka_embed_"):
        return None
    result = await db.execute(
        select(Workspace).where(
            Workspace.embed_key_hash == sha256_hex(key),
            Workspace.embed_enabled.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def embed_chat(
    db: AsyncSession,
    *,
    workspace: Workspace,
    key: str,
    message: str,
    session_id: str | None,
) -> EmbedChatOut:
    allowed, retry_after = embed_limiter.hit(
        f"embed:{workspace.id}:{session_id or 'anon'}", EMBED_RATE_LIMIT
    )
    if not allowed:
        raise ValueError(f"请求过于频繁，请 {retry_after} 秒后重试")

    # 用 uuid5 派生会话线程 id，避免外部传入的 session_id 撞上普通对话线程。
    sid = str(
        uuid5(NAMESPACE_URL, f"embed:{workspace.id}:{session_id or uuid4()}")
    )
    thread = (
        await db.execute(select(Thread).where(Thread.id == sid))
    ).scalar_one_or_none()
    if thread is None or thread.workspace_id != workspace.id:
        thread = Thread(
            id=sid,
            workspace_id=workspace.id,
            user_id=workspace.owner_id,
            title=EMBED_TITLE,
        )
        db.add(thread)
        await db.commit()

    try:
        hits, _ = await retrieve(db, workspace, message)
    except Exception as exc:  # noqa: BLE001
        logger.warning("embed retrieval failed: %s", exc)
        hits = []
    context, citations = build_context(hits, workspace.max_context_tokens)
    if not context:
        answer = "根据现有资料无法确定。请联系站点管理员先上传并嵌入相关文档。"
        db.add(Message(thread_id=thread.id, role="user", content=message, mode="query"))
        db.add(Message(thread_id=thread.id, role="assistant", content=answer, mode="query"))
        await db.commit()
        return EmbedChatOut(answer=answer, citations=[])

    configs = await resolve_provider_configs(db, workspace.id)
    llm = build_llm(configs["llm"])
    history = await load_history(db, thread.id, workspace.history_max_tokens)
    messages = build_messages(
        workspace,
        mode="query",
        context=context,
        history=history,
        question=message,
    )
    response = await llm.chat(messages)
    answer = (response.content or "").strip()
    db.add(Message(thread_id=thread.id, role="user", content=message, mode="query"))
    db.add(
        Message(
            thread_id=thread.id,
            role="assistant",
            content=answer,
            mode="query",
            model=getattr(llm, "model", ""),
            citations=citations,
        )
    )
    await db.commit()
    return EmbedChatOut(answer=answer, citations=citations)
