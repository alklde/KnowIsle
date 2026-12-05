from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.db.models import User, Workspace
from app.db.session import get_db
from app.schemas.schemas import (
    EmbedChatIn,
    EmbedChatOut,
    EmbedKeyOut,
    EmbedSettingsOut,
    EmbedToggleIn,
)
from app.services import embed_service
from app.services.audit import record_audit

admin_router = APIRouter(prefix="/workspaces/{workspace_id}/embed", tags=["embed"])
public_router = APIRouter(prefix="/embed", tags=["embed"])

WIDGET_JS = Path(__file__).resolve().parents[2] / "templates" / "embed_widget.js"


def _settings(workspace: Workspace, base_url: str) -> EmbedSettingsOut:
    placeholder = "YOUR_EMBED_KEY"
    return EmbedSettingsOut(
        enabled=workspace.embed_enabled,
        hint=workspace.embed_key_hint,
        snippet=embed_service.snippet_for(base_url, placeholder),
    )


@admin_router.get("", response_model=EmbedSettingsOut)
async def get_embed_settings(
    request: Request,
    workspace: Workspace = Depends(require_role("admin")),
) -> EmbedSettingsOut:
    return _settings(workspace, str(request.base_url).rstrip("/"))


@admin_router.put("", response_model=EmbedSettingsOut)
async def update_embed_settings(
    payload: EmbedToggleIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("admin")),
    user: User = Depends(get_current_user),
) -> EmbedSettingsOut:
    workspace.embed_enabled = payload.enabled
    if payload.enabled and not workspace.embed_key_hash:
        key, key_hash, hint = embed_service.generate_key()
        workspace.embed_key_hash = key_hash
        workspace.embed_key_hint = hint
    await db.commit()
    await db.refresh(workspace)
    await record_audit(
        db,
        user_id=user.id,
        action="embed.toggle",
        target=workspace.id,
        detail={"enabled": payload.enabled},
    )
    return _settings(workspace, str(request.base_url).rstrip("/"))


@admin_router.post("/rotate", response_model=EmbedKeyOut)
async def rotate_embed_key(
    request: Request,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("admin")),
    user: User = Depends(get_current_user),
) -> EmbedKeyOut:
    key, key_hash, hint = embed_service.generate_key()
    workspace.embed_key_hash = key_hash
    workspace.embed_key_hint = hint
    workspace.embed_enabled = True
    await db.commit()
    await db.refresh(workspace)
    await record_audit(
        db, user_id=user.id, action="embed.rotate", target=workspace.id
    )
    base_url = str(request.base_url).rstrip("/")
    return EmbedKeyOut(
        enabled=True,
        hint=hint,
        snippet=embed_service.snippet_for(base_url, key),
        key=key,
    )


@public_router.get("/widget.js")
async def widget_script() -> Response:
    source = WIDGET_JS.read_text(encoding="utf-8") if WIDGET_JS.exists() else ""
    return Response(
        content=source,
        media_type="application/javascript; charset=utf-8",
        headers={
            "Cache-Control": "public, max-age=300",
            "Access-Control-Allow-Origin": "*",
        },
    )


@public_router.get("/{key}/config")
async def embed_config(
    key: str, db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    workspace = await embed_service.workspace_by_key(db, key)
    if workspace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid embed key")
    return {"name": workspace.name}


@public_router.post("/{key}/chat", response_model=EmbedChatOut)
async def embed_chat_endpoint(
    key: str,
    payload: EmbedChatIn,
    db: AsyncSession = Depends(get_db),
) -> EmbedChatOut:
    workspace = await embed_service.workspace_by_key(db, key)
    if workspace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid embed key")
    try:
        return await embed_service.embed_chat(
            db,
            workspace=workspace,
            key=key,
            message=payload.message,
            session_id=payload.session_id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
