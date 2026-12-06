from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import generate_api_key
from app.core.deps import get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.models import ApiKey, User
from app.db.session import get_db
from app.schemas.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    LoginIn,
    PasswordChangeIn,
    RefreshIn,
    RegisterIn,
    TokenOut,
    UserOut,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])


async def _token_pair(user: User) -> TokenOut:
    version = int(user.token_version or 0)
    return TokenOut(
        access_token=create_access_token(user.id, version),
        refresh_token=create_refresh_token(user.id, version),
    )


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenOut:
    existing = await db.execute(select(User).where(User.username == payload.username))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "username already exists")

    count = await db.scalar(select(func.count()).select_from(User))
    if count and not settings.allow_registration:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "registration is closed; ask an administrator to create your account",
        )
    if count and settings.registration_invite_code:
        if not payload.invite_code or not secrets.compare_digest(
            payload.invite_code, settings.registration_invite_code
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid invite code")
    role = "admin" if not count else "member"
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=role,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    await record_audit(
        db,
        user_id=user.id,
        action="auth.register",
        target=user.username,
        ip=request.client.host if request.client else "",
    )
    return await _token_pair(user)


@router.post("/login", response_model=TokenOut)
async def login(
    payload: LoginIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenOut:
    result = await db.execute(select(User).where(User.username == payload.username))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid username or password")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "account disabled")
    user.last_login_at = datetime.now(UTC)
    await db.commit()
    await record_audit(
        db,
        user_id=user.id,
        action="auth.login",
        target=user.username,
        ip=request.client.host if request.client else "",
    )
    return await _token_pair(user)


@router.post("/refresh", response_model=TokenOut)
async def refresh(payload: RefreshIn, db: AsyncSession = Depends(get_db)) -> TokenOut:
    try:
        data = decode_token(payload.refresh_token, expected_type="refresh")
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    result = await db.execute(select(User).where(User.id == data.get("sub")))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    if int(data.get("ver", 0)) != int(user.token_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token has been revoked")
    return await _token_pair(user)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: PasswordChangeIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    # Invalidates every outstanding access/refresh token for this account.
    user.token_version = int(user.token_version or 0) + 1
    await db.commit()
    await record_audit(
        db,
        user_id=user.id,
        action="auth.password.change",
        target=user.username,
        ip=request.client.host if request.client else "",
    )


@router.get("/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[ApiKey]:
    result = await db.execute(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    )
    return list(result.scalars())


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: ApiKeyCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ApiKeyCreated:
    raw, key_hash = generate_api_key()
    expires_at = (
        datetime.now(UTC) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    api_key = ApiKey(
        user_id=user.id,
        name=payload.name,
        key_hash=key_hash,
        prefix=raw[:12],
        scopes=payload.scopes,
        expires_at=expires_at,
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)
    await record_audit(db, user_id=user.id, action="auth.api_key.create", target=api_key.id)
    return ApiKeyCreated(
        id=api_key.id,
        name=api_key.name,
        prefix=api_key.prefix,
        scopes=api_key.scopes,
        expires_at=api_key.expires_at,
        last_used_at=api_key.last_used_at,
        created_at=api_key.created_at,
        key=raw,
    )


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_api_key(
    key_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    result = await db.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id)
    )
    api_key = result.scalar_one_or_none()
    if api_key is not None:
        await db.delete(api_key)
        await db.commit()
        await record_audit(db, user_id=user.id, action="auth.api_key.delete", target=key_id)
