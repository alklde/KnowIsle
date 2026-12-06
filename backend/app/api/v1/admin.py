from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_admin
from app.core.security import hash_password
from app.db.models import AuditLog, Job, User
from app.db.session import get_db
from app.schemas.schemas import (
    AdminPasswordResetIn,
    AdminUserCreateIn,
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


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: AdminUserCreateIn,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
) -> User:
    existing = await db.execute(select(User).where(User.username == payload.username))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "username already exists")
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    await record_audit(
        db, user_id=admin.id, action="admin.user.create", target=user.id,
        detail={"username": user.username, "role": user.role},
    )
    return user


@router.post("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_user_password(
    user_id: str,
    payload: AdminPasswordResetIn,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
) -> None:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    user.password_hash = hash_password(payload.new_password)
    user.token_version = int(user.token_version or 0) + 1
    await db.commit()
    await record_audit(
        db, user_id=admin.id, action="admin.user.password_reset", target=user.id
    )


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


@router.get("/audit/export")
async def export_audit(
    limit: int = 10000,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> Response:
    result = await db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 50000))
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["created_at", "user_id", "action", "target", "ip", "detail"])
    for entry in result.scalars():
        writer.writerow([
            entry.created_at.isoformat(),
            entry.user_id or "",
            entry.action,
            entry.target,
            entry.ip,
            entry.detail,
        ])
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-{stamp}.csv"'},
    )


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
