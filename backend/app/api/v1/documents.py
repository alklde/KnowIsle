from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, require_role
from app.core.ratelimit import rate_limit
from app.db.models import Document, User, Workspace, WorkspaceDocument
from app.db.session import get_db
from app.schemas.schemas import (
    DocumentOut,
    EmbedRequest,
    SyncConfigIn,
    SyncConfigOut,
    WorkspaceDocumentOut,
)
from app.services.audit import record_audit
from app.services.governance import assert_capacity
from app.services.ingestion import (
    delete_document,
    queue_embedding,
    remove_workspace_document,
    save_upload,
)

router = APIRouter(tags=["documents"])


def _doc_out(document: Document) -> DocumentOut:
    return DocumentOut.model_validate(document)


def _link_out(link: WorkspaceDocument, document: Document | None) -> WorkspaceDocumentOut:
    return WorkspaceDocumentOut(
        id=link.id,
        workspace_id=link.workspace_id,
        document_id=link.document_id,
        status=link.status,
        chunk_count=link.chunk_count,
        error=link.error,
        embedded_at=link.embedded_at,
        created_at=link.created_at,
        document=_doc_out(document) if document else None,
    )


@router.post(
    "/documents/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED
)
async def upload_document(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    _: None = Depends(
        rate_limit("upload", lambda: settings.rate_limit_upload_per_minute)
    ),
) -> Document:
    data = await file.read()
    try:
        document = await save_upload(
            db,
            user=user,
            filename=file.filename or "untitled",
            mime=file.content_type or "",
            data=data,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    await record_audit(
        db,
        user_id=user.id,
        action="document.upload",
        target=document.id,
        detail={"filename": document.filename, "size": document.size_bytes},
    )
    return document


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Document]:
    query = select(Document).order_by(Document.created_at.desc())
    if user.role != "admin":
        query = query.where(Document.uploaded_by == user.id)
    result = await db.execute(query)
    return list(result.scalars())


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Document:
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    if document.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to document")
    return document


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    if document.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to document")
    await record_audit(
        db, user_id=user.id, action="document.delete", target=document.id
    )
    await delete_document(db, document)


def _sync_out(document: Document) -> SyncConfigOut:
    return SyncConfigOut(
        document_id=document.id,
        enabled=document.sync_enabled,
        interval_minutes=document.sync_interval_minutes,
        next_sync_at=document.next_sync_at,
        last_synced_at=document.last_synced_at,
    )


@router.patch("/documents/{document_id}/sync", response_model=SyncConfigOut)
async def configure_sync(
    document_id: str,
    payload: SyncConfigIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SyncConfigOut:
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    if document.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to document")
    config = document.source_config or {}
    if payload.enabled and not (config.get("source_type") and config.get("url")):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "only collected documents with a source URL can be scheduled",
        )
    document.sync_enabled = payload.enabled
    document.sync_interval_minutes = payload.interval_minutes
    document.next_sync_at = (
        datetime.now(UTC) + timedelta(minutes=payload.interval_minutes)
        if payload.enabled
        else None
    )
    await db.commit()
    await db.refresh(document)
    await record_audit(
        db,
        user_id=user.id,
        action="document.sync.configure",
        target=document.id,
        detail=payload.model_dump(),
    )
    return _sync_out(document)


@router.post("/documents/{document_id}/sync/run", status_code=status.HTTP_202_ACCEPTED)
async def run_sync_now(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    if document.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to document")
    if not document.sync_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "scheduled sync is disabled")
    document.next_sync_at = datetime.now(UTC)
    await db.commit()
    return {"ok": True, "queued": True}


@router.post(
    "/workspaces/{workspace_id}/documents",
    response_model=WorkspaceDocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def embed_document(
    payload: EmbedRequest,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WorkspaceDocumentOut:
    result = await db.execute(select(Document).where(Document.id == payload.document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    if document.uploaded_by != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to document")

    existing = await db.execute(
        select(WorkspaceDocument).where(
            WorkspaceDocument.workspace_id == workspace.id,
            WorkspaceDocument.document_id == document.id,
        )
    )
    already_linked = existing.scalar_one_or_none() is not None
    try:
        await assert_capacity(
            db,
            workspace,
            extra_documents=0 if already_linked else 1,
            extra_bytes=0 if already_linked else document.size_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    link = await queue_embedding(
        db, workspace=workspace, document=document, async_mode=payload.async_mode
    )
    await record_audit(
        db,
        user_id=user.id,
        action="workspace.document.embed",
        target=workspace.id,
        detail={"document_id": document.id},
    )
    return _link_out(link, document)


@router.get(
    "/workspaces/{workspace_id}/documents", response_model=list[WorkspaceDocumentOut]
)
async def list_workspace_documents(
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
) -> list[WorkspaceDocumentOut]:
    result = await db.execute(
        select(WorkspaceDocument, Document)
        .join(Document, Document.id == WorkspaceDocument.document_id)
        .where(WorkspaceDocument.workspace_id == workspace.id)
        .order_by(WorkspaceDocument.created_at.desc())
    )
    return [_link_out(link, document) for link, document in result.all()]


@router.get(
    "/workspaces/{workspace_id}/documents/{document_id}/status",
    response_model=WorkspaceDocumentOut,
)
async def document_status(
    document_id: str,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceDocumentOut:
    result = await db.execute(
        select(WorkspaceDocument).where(
            WorkspaceDocument.workspace_id == workspace.id,
            WorkspaceDocument.document_id == document_id,
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document is not embedded here")
    doc_result = await db.execute(select(Document).where(Document.id == document_id))
    return _link_out(link, doc_result.scalar_one_or_none())


@router.delete(
    "/workspaces/{workspace_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unembed_document(
    document_id: str,
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    await remove_workspace_document(db, workspace, document_id)
    await record_audit(
        db,
        user_id=user.id,
        action="workspace.document.remove",
        target=workspace.id,
        detail={"document_id": document_id},
    )
