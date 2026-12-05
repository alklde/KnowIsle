from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


async def record_audit(
    db: AsyncSession,
    *,
    user_id: str | None,
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    ip: str = "",
    commit: bool = True,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            target=target,
            detail=detail or {},
            ip=ip,
        )
    )
    if commit:
        await db.commit()
