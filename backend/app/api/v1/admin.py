from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_admin
from app.db.models import AuditLog, Job, User
from app.db.session import get_db
from app.schemas.schemas import (
    AuditLogOut,
    JobOut,
    UserAdminUpdate,
    UserOut,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
async def list_users(
    db: AsyncSession = Depends(get_db), _: User = Depends(require_admin)
) -> list[User]:
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    return list(result.scalars())


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str,
    payload: UserAdminUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
) -> User:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    if payload.role is not None:
        if payload.role not in {"admin", "member"}:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid role")
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    await db.commit()
    await db.refresh(user)
    await record_audit(
        db,
        user_id=admin.id,
        action="admin.user.update",
        target=user.id,
        detail=payload.model_dump(exclude_none=True),
    )
    return user


@router.get("/audit", response_model=list[AuditLogOut])
async def list_audit(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[AuditLog]:
    result = await db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 500))
    )
    return list(result.scalars())


@router.get("/jobs", response_model=list[JobOut])
async def list_jobs(
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[Job]:
    result = await db.execute(
        select(Job).order_by(Job.created_at.desc()).limit(min(limit, 500))
    )
    return list(result.scalars())
