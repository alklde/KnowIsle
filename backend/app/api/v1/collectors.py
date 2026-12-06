from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.base import CollectorError
from app.core.deps import get_current_user, get_workspace
from app.db.models import User, WorkspaceDocument
from app.db.session import get_db
from app.schemas.schemas import (
    CollectorInfoOut,
    CollectPreviewOut,
    CollectRequest,
    CollectResultOut,
    DocumentOut,
    WorkspaceDocumentOut,
)
from app.services.audit import record_audit
from app.services.collector_service import (
    collect,
    collector_catalog,
    ingest_collected,
)
from app.services.governance import assert_capacity

router = APIRouter(prefix="/collectors", tags=["collectors"])

PREVIEW_CHARS = 12_000


def _link_out(
    link: WorkspaceDocument, document_payload: DocumentOut
) -> WorkspaceDocumentOut:
    return WorkspaceDocumentOut(
        id=link.id,
        workspace_id=link.workspace_id,
        document_id=link.document_id,
        status=link.status,
        chunk_count=link.chunk_count,
        error=link.error,
        embedded_at=link.embedded_at,
        created_at=link.created_at,
        document=document_payload,
    )


@router.get("", response_model=list[CollectorInfoOut])
async def list_collectors(
    user: User = Depends(get_current_user),
) -> list[CollectorInfoOut]:
    return [CollectorInfoOut(**item) for item in collector_catalog()]


@router.post("/preview", response_model=CollectPreviewOut)
async def preview_collect(
    payload: CollectRequest,
    user: User = Depends(get_current_user),
) -> CollectPreviewOut:
    try:
        collected = await collect(payload.source_type, payload.url, payload.options)
    except CollectorError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"抓取失败：{exc}") from exc
    return CollectPreviewOut(
        source_type=collected.source_type,
        source_uri=collected.source_uri,
        title=collected.title,
        text=collected.text[:PREVIEW_CHARS],
        char_count=len(collected.text),
        truncated=len(collected.text) > PREVIEW_CHARS,
        metadata=collected.metadata,
        warnings=collected.warnings,
    )


@router.post("/ingest", response_model=CollectResultOut, status_code=status.HTTP_201_CREATED)
async def ingest_collect(
    payload: CollectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CollectResultOut:
    workspace = None
    if payload.workspace_id:
        workspace = await get_workspace(payload.workspace_id, db, user, "member")
    try:
        collected = await collect(payload.source_type, payload.url, payload.options)
        if workspace is not None:
            await assert_capacity(
                db, workspace, extra_bytes=len(collected.text.encode("utf-8"))
            )
        document, link, deduplicated = await ingest_collected(
            db,
            user=user,
            collected=collected,
            workspace=workspace,
            async_mode=payload.async_mode,
            source_options=payload.options,
        )
    except CollectorError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"抓取失败：{exc}") from exc

    document_payload = DocumentOut.model_validate(document)
    await record_audit(
        db,
        user_id=user.id,
        action="collector.ingest",
        target=document.id,
        detail={
            "source_type": collected.source_type,
            "source_uri": collected.source_uri,
            "workspace_id": payload.workspace_id,
            "deduplicated": deduplicated,
        },
    )
    return CollectResultOut(
        document=document_payload,
        link=_link_out(link, document_payload) if link is not None else None,
        deduplicated=deduplicated,
    )
