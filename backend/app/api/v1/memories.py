from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.db.models import Memory, Thread, User, Workspace
from app.db.session import get_db
from app.schemas.schemas import (
    MemoryIn,
    MemoryOut,
    MemoryReflectIn,
)
from app.services import memory_service
from app.services.audit import record_audit

router = APIRouter(
    prefix="/workspaces/{workspace_id}/memories",
    tags=["memories"],
)


@router.get("", response_model=list[MemoryOut])
async def list_memories(
    kind: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
    user: User = Depends(get_current_user),
) -> list[Memory]:
    return await memory_service.list_memories(
        db, workspace=workspace, user_id=user.id, kind=kind
    )


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
async def create_memory(
    payload: MemoryIn,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
    user: User = Depends(get_current_user),
) -> Memory:
    try:
        memory = await memory_service.add_memory(
            db,
            workspace=workspace,
            user_id=user.id,
            content=payload.content,
            kind=payload.kind,
            scope=payload.scope,
            importance=payload.importance,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await record_audit(
        db,
        user_id=user.id,
        action="memory.create",
        target=memory.id,
        detail={"kind": memory.kind, "scope": memory.scope},
    )
    return memory


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(
    memory_id: str,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
    user: User = Depends(get_current_user),
) -> None:
    result = await db.execute(
        select(Memory).where(
            Memory.id == memory_id, Memory.workspace_id == workspace.id
        )
    )
    memory = result.scalar_one_or_none()
    if memory is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "memory not found")
    is_manager = user.role == "admin" or workspace.owner_id == user.id
    if memory.user_id != user.id and not is_manager:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "cannot delete another user's memory")
    await memory_service.delete_memory(db, workspace=workspace, memory=memory)
    await record_audit(
        db, user_id=user.id, action="memory.delete", target=memory_id
    )


@router.post("/reflect", response_model=list[MemoryOut])
async def reflect(
    payload: MemoryReflectIn,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
    user: User = Depends(get_current_user),
) -> list[Memory]:
    result = await db.execute(
        select(Thread).where(
            Thread.id == payload.thread_id,
            Thread.workspace_id == workspace.id,
            Thread.user_id == user.id,
        )
    )
    thread = result.scalar_one_or_none()
    if thread is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "thread not found")
    created = await memory_service.reflect_thread(
        db, workspace=workspace, thread=thread, user_id=user.id
    )
    await record_audit(
        db,
        user_id=user.id,
        action="memory.reflect",
        target=thread.id,
        detail={"created": len(created)},
    )
    return created
