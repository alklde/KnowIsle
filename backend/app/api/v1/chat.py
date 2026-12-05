from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.threads import get_thread_for_chat
from app.core.config import settings
from app.core.deps import get_current_user, require_role
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.db.models import Thread, User, Workspace
from app.db.session import SessionLocal, get_db
from app.schemas.schemas import ChatRequest
from app.services.chat import stream_chat

logger = get_logger(__name__)
router = APIRouter(tags=["chat"])


def _format_sse(event: str, data: object) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


@router.post("/workspaces/{workspace_id}/threads/{thread_id}/stream-chat")
async def stream_chat_endpoint(
    thread_id: str,
    payload: ChatRequest,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    _: None = Depends(rate_limit("chat", lambda: settings.rate_limit_chat_per_minute)),
) -> StreamingResponse:
    await get_thread_for_chat(db, workspace, thread_id, user)

    async def generator() -> AsyncIterator[str]:
        async with SessionLocal() as session:
            ws_result = await session.execute(
                select(Workspace).where(Workspace.id == workspace.id)
            )
            ws = ws_result.scalar_one()
            th_result = await session.execute(
                select(Thread).where(Thread.id == thread_id)
            )
            thread = th_result.scalar_one()
            try:
                async for event in stream_chat(
                    session,
                    workspace=ws,
                    thread=thread,
                    user_id=user.id,
                    request=payload,
                ):
                    yield _format_sse(event["event"], event["data"])
            except Exception as exc:  # noqa: BLE001
                logger.exception("chat stream failed")
                yield _format_sse("error", {"detail": str(exc)})

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/workspaces/{workspace_id}/threads/{thread_id}/chat")
async def chat_endpoint(
    thread_id: str,
    payload: ChatRequest,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    _: None = Depends(rate_limit("chat", lambda: settings.rate_limit_chat_per_minute)),
) -> dict:
    thread = await get_thread_for_chat(db, workspace, thread_id, user)
    answer = ""
    citations: list = []
    done: dict = {}
    async for event in stream_chat(
        db, workspace=workspace, thread=thread, user_id=user.id, request=payload
    ):
        if event["event"] == "token":
            answer += event["data"].get("delta", "")
        elif event["event"] == "citations":
            citations = event["data"]
        elif event["event"] == "done":
            done = event["data"]
    return {"answer": answer, "citations": citations, **done}
