from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import sha256_hex
from app.core.security import decode_token
from app.db.models import ApiKey, User, Workspace, WorkspaceMember
from app.db.session import get_db

bearer = HTTPBearer(auto_error=False)

ROLE_LEVEL = {"member": 1, "admin": 2, "owner": 3}
API_KEY_SCOPES = {"read", "chat", "documents", "admin"}


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def required_api_scope(path: str) -> str:
    """Map an API path to the minimum API-key scope.

    Empty scopes on legacy keys mean "all scopes"; admin implies every scope.
    """

    if "/admin" in path or "/settings" in path:
        return "admin"
    if "/chat" in path or "stream-chat" in path:
        return "chat"
    if any(part in path for part in ("/documents", "/collectors", "/flows", "/mcp")):
        return "documents"
    if "/auth/api-keys" in path:
        return "admin"
    return "read"


def key_allows(scopes: list[str], required: str) -> bool:
    if not scopes:
        return True
    scope_set = set(scopes)
    return "admin" in scope_set or required in scope_set


async def _user_from_api_key(
    raw_key: str, db: AsyncSession, path: str = ""
) -> User | None:
    key_hash = sha256_hex(raw_key)
    result = await db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
    api_key = result.scalar_one_or_none()
    if api_key is None:
        return None
    expires_at = _as_utc(api_key.expires_at)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key expired")
    required = required_api_scope(path)
    if not key_allows(list(api_key.scopes or []), required):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"API key is missing the '{required}' scope",
        )
    api_key.last_used_at = datetime.now(UTC)
    await db.commit()
    result = await db.execute(select(User).where(User.id == api_key.user_id))
    return result.scalar_one_or_none()


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> User:
    user: User | None = None
    if x_api_key:
        user = await _user_from_api_key(x_api_key, db, request.url.path)
    elif credentials is not None:
        try:
            payload = decode_token(credentials.credentials, expected_type="access")
        except ValueError as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
        result = await db.execute(select(User).where(User.id == payload.get("sub")))
        user = result.scalar_one_or_none()
        if user is not None and int(payload.get("ver", 0)) != int(user.token_version or 0):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token has been revoked")

    if user is None or not user.is_active:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin privileges required")
    return user


async def workspace_role(db: AsyncSession, workspace: Workspace, user: User) -> str | None:
    if workspace.owner_id == user.id or user.role == "admin":
        return "owner"
    result = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.user_id == user.id,
        )
    )
    member = result.scalar_one_or_none()
    return member.role if member else None


async def get_workspace(
    workspace_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    min_role: str = "member",
) -> Workspace:
    result = await db.execute(select(Workspace).where(Workspace.id == workspace_id))
    workspace = result.scalar_one_or_none()
    if workspace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workspace not found")
    role = await workspace_role(db, workspace, user)
    if role is None or ROLE_LEVEL.get(role, 0) < ROLE_LEVEL[min_role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to workspace")
    return workspace


def require_role(min_role: str):
    async def dependency(
        workspace_id: str,
        db: AsyncSession = Depends(get_db),
        user: User = Depends(get_current_user),
    ) -> Workspace:
        return await get_workspace(workspace_id, db, user, min_role)

    return dependency
