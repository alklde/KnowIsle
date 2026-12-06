from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, require_role
from app.db.models import User, Workspace, WorkspaceMember
from app.db.session import get_db
from app.schemas.schemas import (
    MemberIn,
    MemberOut,
    UsageOut,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)
from app.services.audit import record_audit
from app.services.governance import quota_summary, workspace_usage

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", name.strip().lower()).strip("-")
    return slug or f"workspace-{uuid.uuid4().hex[:8]}"


@router.get("", response_model=list[WorkspaceOut])
async def list_workspaces(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Workspace]:
    if user.role == "admin":
        result = await db.execute(select(Workspace).order_by(Workspace.created_at.desc()))
        return list(result.scalars())
    member_ids = select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id)
    result = await db.execute(
        select(Workspace)
        .where(or_(Workspace.owner_id == user.id, Workspace.id.in_(member_ids)))
        .order_by(Workspace.created_at.desc())
    )
    return list(result.scalars())


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Workspace:
    slug = payload.slug or _slugify(payload.name)
    existing = await db.execute(select(Workspace).where(Workspace.slug == slug))
    if existing.scalar_one_or_none() is not None:
        slug = f"{slug}-{uuid.uuid4().hex[:6]}"

    workspace = Workspace(
        name=payload.name,
        slug=slug,
        owner_id=user.id,
        description=payload.description,
        system_prompt="",
        top_n=settings.default_top_n,
        similarity_threshold=settings.default_similarity_threshold,
        chunk_size=settings.default_chunk_size,
        chunk_overlap=settings.default_chunk_overlap,
        max_context_tokens=settings.default_max_context_tokens,
        history_max_tokens=settings.default_history_max_tokens,
    )
    db.add(workspace)
    await db.commit()
    await db.refresh(workspace)
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="owner"))
    await db.commit()
    await record_audit(db, user_id=user.id, action="workspace.create", target=workspace.id)
    return workspace


@router.get("/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace_detail(
    workspace: Workspace = Depends(require_role("member")),
) -> Workspace:
    return workspace


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
async def update_workspace(
    payload: WorkspaceUpdate,
    workspace: Workspace = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Workspace:
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if value is not None:
            setattr(workspace, key, value)
    await db.commit()
    await db.refresh(workspace)
    await record_audit(
        db, user_id=user.id, action="workspace.update", target=workspace.id, detail=data
    )
    return workspace


@router.get("/{workspace_id}/usage", response_model=UsageOut)
async def workspace_quota(
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
) -> dict:
    usage = await workspace_usage(db, workspace)
    return quota_summary(workspace, usage)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(
    workspace: Workspace = Depends(require_role("owner")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    from app.providers.registry import build_vectorstore
    from app.services.provider_service import resolve_provider_configs

    configs = await resolve_provider_configs(db, workspace.id)
    vectorstore = build_vectorstore(configs["vectorstore"])
    try:
        await vectorstore.delete_collection(workspace.vector_collection)
    except Exception:  # noqa: BLE001
        pass
    await record_audit(db, user_id=user.id, action="workspace.delete", target=workspace.id)
    await db.delete(workspace)
    await db.commit()


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
async def list_members(
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    result = await db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace.id)
    )
    rows = []
    for member, user in result.all():
        rows.append(
            {
                "id": member.id,
                "workspace_id": member.workspace_id,
                "user_id": member.user_id,
                "role": member.role,
                "username": user.username,
                "created_at": member.created_at,
            }
        )
    return rows


@router.post("/{workspace_id}/members", response_model=MemberOut)
async def add_member(
    payload: MemberIn,
    workspace: Workspace = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WorkspaceMember:
    if payload.user_id:
        result = await db.execute(select(User).where(User.id == payload.user_id))
    elif payload.username:
        result = await db.execute(select(User).where(User.username == payload.username))
    else:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "user_id or username is required"
        )
    target_user = result.scalar_one_or_none()
    if target_user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    if payload.role not in {"member", "admin", "owner"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid role")
    existing = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.user_id == target_user.id,
        )
    )
    member = existing.scalar_one_or_none()
    if member is None:
        member = WorkspaceMember(
            workspace_id=workspace.id, user_id=target_user.id, role=payload.role
        )
        db.add(member)
    else:
        member.role = payload.role
    await db.commit()
    await db.refresh(member)
    await record_audit(
        db,
        user_id=user.id,
        action="workspace.member.add",
        target=workspace.id,
        detail={"user_id": target_user.id, "role": payload.role},
    )
    return member


@router.delete(
    "/{workspace_id}/members/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_member(
    member_user_id: str,
    workspace: Workspace = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    result = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.user_id == member_user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is not None:
        await db.delete(member)
        await db.commit()
    await record_audit(
        db,
        user_id=user.id,
        action="workspace.member.remove",
        target=workspace.id,
        detail={"user_id": member_user_id},
    )
