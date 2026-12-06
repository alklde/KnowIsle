from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Document, Workspace, WorkspaceDocument, WorkspaceMember


async def workspace_usage(db: AsyncSession, workspace: Workspace) -> dict[str, int]:
    document_count = int(
        await db.scalar(
            select(func.count(WorkspaceDocument.id)).where(
                WorkspaceDocument.workspace_id == workspace.id
            )
        )
        or 0
    )
    storage_bytes = int(
        await db.scalar(
            select(func.coalesce(func.sum(Document.size_bytes), 0))
            .select_from(WorkspaceDocument)
            .join(Document, Document.id == WorkspaceDocument.document_id)
            .where(WorkspaceDocument.workspace_id == workspace.id)
        )
        or 0
    )
    chunk_count = int(
        await db.scalar(
            select(func.coalesce(func.sum(WorkspaceDocument.chunk_count), 0)).where(
                WorkspaceDocument.workspace_id == workspace.id
            )
        )
        or 0
    )
    member_count = int(
        await db.scalar(
            select(func.count(WorkspaceMember.id)).where(
                WorkspaceMember.workspace_id == workspace.id
            )
        )
        or 0
    )
    return {
        "document_count": document_count,
        "storage_bytes": storage_bytes,
        "chunk_count": chunk_count,
        "member_count": member_count,
    }


async def assert_capacity(
    db: AsyncSession, workspace: Workspace, *, extra_documents: int = 1, extra_bytes: int = 0
) -> None:
    usage = await workspace_usage(db, workspace)
    max_documents = workspace.max_documents or settings.max_workspace_documents
    max_storage_mb = workspace.max_storage_mb or settings.max_workspace_storage_mb
    if max_documents > 0 and usage["document_count"] + extra_documents > max_documents:
        raise ValueError(
            f"workspace document quota exceeded ({usage['document_count']}/{max_documents}); "
            "increase the quota or remove documents"
        )
    max_bytes = max_storage_mb * 1024 * 1024
    if max_bytes > 0 and usage["storage_bytes"] + extra_bytes > max_bytes:
        raise ValueError(
            f"workspace storage quota exceeded ({usage['storage_bytes']}/{max_bytes} bytes); "
            "increase the quota or remove documents"
        )


def quota_summary(workspace: Workspace, usage: dict[str, int]) -> dict[str, int]:
    return {
        "workspace_id": workspace.id,
        "document_count": usage["document_count"],
        "storage_bytes": usage["storage_bytes"],
        "chunk_count": usage["chunk_count"],
        "member_count": usage["member_count"],
        "max_documents": workspace.max_documents or settings.max_workspace_documents,
        "max_storage_mb": workspace.max_storage_mb or settings.max_workspace_storage_mb,
        "retention_days": workspace.retention_days,
    }
