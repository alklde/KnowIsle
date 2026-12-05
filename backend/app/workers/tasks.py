from __future__ import annotations

from sqlalchemy import select

from app.core.logging import get_logger
from app.db.models import Document, Job, Workspace
from app.db.session import SessionLocal
from app.services.ingestion import embed_document

logger = get_logger(__name__)


async def ingest_document(ctx: dict, workspace_id: str, document_id: str) -> dict:
    logger.info("worker ingesting document=%s workspace=%s", document_id, workspace_id)
    async with SessionLocal() as db:
        job = Job(
            type="ingest_document",
            status="running",
            payload={"workspace_id": workspace_id, "document_id": document_id},
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)

        ws_result = await db.execute(select(Workspace).where(Workspace.id == workspace_id))
        workspace = ws_result.scalar_one_or_none()
        doc_result = await db.execute(select(Document).where(Document.id == document_id))
        document = doc_result.scalar_one_or_none()
        if workspace is None or document is None:
            logger.warning("workspace or document not found, skipping job")
            job.status = "failed"
            job.error = "workspace or document not found"
            await db.commit()
            return {"ok": False, "reason": "not_found"}

        link = await embed_document(db, workspace=workspace, document=document)
        job.status = "completed" if link.status == "embedded" else "failed"
        job.error = link.error
        job.result = {"workspace_id": workspace_id, "document_id": document_id, "status": link.status}
        await db.commit()
        return {"ok": link.status == "embedded", "status": link.status, "error": link.error}
