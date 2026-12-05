from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.db.models import Message, Thread, User, Workspace
from app.db.session import get_db
from app.schemas.schemas import MessageOut, ThreadCreate, ThreadOut, ThreadUpdate
from app.services.chat import create_thread

router = APIRouter(tags=["threads"])


async def _get_thread(db: AsyncSession, workspace: Workspace, thread_id: str, user: User) -> Thread:
    result = await db.execute(
        select(Thread).where(Thread.id == thread_id, Thread.workspace_id == workspace.id)
    )
    thread = result.scalar_one_or_none()
    if thread is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "thread not found")
    if thread.user_id != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to thread")
    return thread


@router.get("/workspaces/{workspace_id}/threads", response_model=list[ThreadOut])
async def list_threads(
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Thread]:
    query = select(Thread).where(Thread.workspace_id == workspace.id)
    if user.role != "admin":
        query = query.where(Thread.user_id == user.id)
    result = await db.execute(query.order_by(Thread.updated_at.desc()))
    return list(result.scalars())


@router.post(
    "/workspaces/{workspace_id}/threads",
    response_model=ThreadOut,
    status_code=status.HTTP_201_CREATED,
)
async def new_thread(
    payload: ThreadCreate,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Thread:
    return await create_thread(
        db, workspace_id=workspace.id, user_id=user.id, title=payload.title
    )


@router.patch("/workspaces/{workspace_id}/threads/{thread_id}", response_model=ThreadOut)
async def rename_thread(
    thread_id: str,
    payload: ThreadUpdate,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Thread:
    thread = await _get_thread(db, workspace, thread_id, user)
    thread.title = payload.title
    await db.commit()
    await db.refresh(thread)
    return thread


@router.delete(
    "/workspaces/{workspace_id}/threads/{thread_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_thread(
    thread_id: str,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    thread = await _get_thread(db, workspace, thread_id, user)
    await db.delete(thread)
    await db.commit()


@router.get(
    "/workspaces/{workspace_id}/threads/{thread_id}/messages",
    response_model=list[MessageOut],
)
async def list_messages(
    thread_id: str,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Message]:
    await _get_thread(db, workspace, thread_id, user)
    result = await db.execute(
        select(Message)
        .where(Message.thread_id == thread_id)
        .order_by(Message.created_at.asc())
    )
    return list(result.scalars())


async def get_thread_for_chat(
    db: AsyncSession, workspace: Workspace, thread_id: str, user: User
) -> Thread:
    return await _get_thread(db, workspace, thread_id, user)
