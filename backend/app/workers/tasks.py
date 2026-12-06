from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, func, or_, select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import AuditLog, ChatUpload, Document, Workspace, WorkspaceDocument
from app.db.session import SessionLocal
from app.services.collector_service import collect, refresh_collected
from app.services.ingestion import embed_document
from app.services.jobs import (
    get_or_create_job,
    mark_failed,
    mark_running,
    mark_succeeded,
    utcnow,
)

logger = get_logger(__name__)


async def ingest_document(ctx: dict, workspace_id: str, document_id: str) -> dict:
    """Idempotent embedding job with bounded retries.

    A unique dedupe_key means arq retries update one Job row instead of
    appending a new row per attempt.
    """
    logger.info("worker ingesting document=%s workspace=%s", document_id, workspace_id)
    async with SessionLocal() as db:
        job = await get_or_create_job(
            db,
            job_type="ingest_document",
            payload={"workspace_id": workspace_id, "document_id": document_id},
            dedupe_key=f"ingest:{workspace_id}:{document_id}",
            max_attempts=3,
        )
        await mark_running(db, job, int(ctx.get("job_try", 1)))

        ws_result = await db.execute(select(Workspace).where(Workspace.id == workspace_id))
        workspace = ws_result.scalar_one_or_none()
        doc_result = await db.execute(select(Document).where(Document.id == document_id))
        document = doc_result.scalar_one_or_none()
        if workspace is None or document is None:
            logger.warning("workspace or document not found, skipping job")
            await mark_failed(db, job, "workspace or document not found", retryable=False)
            return {"ok": False, "reason": "not_found"}

        try:
            link = await embed_document(db, workspace=workspace, document=document)
        except Exception as exc:  # noqa: BLE001 - transient DB/embedding failure
            logger.exception("ingest failed document=%s", document_id)
            retry = await mark_failed(db, job, str(exc), retryable=True)
            if retry:
                raise
            return {"ok": False, "error": str(exc)}

        if link.status != "embedded":
            await mark_failed(db, job, link.error or "embedding failed", retryable=False)
            return {"ok": False, "status": link.status, "error": link.error}

        await mark_succeeded(
            db,
            job,
            {"workspace_id": workspace_id, "document_id": document_id, "status": "embedded"},
        )
        return {"ok": True, "status": "embedded"}


async def _acquire_cron_lock(name: str, ttl_seconds: int = 600) -> tuple[bool, object]:
    """Only one replica should run a cron task; Redis is the shared lock."""
    if settings.rate_limit_backend != "redis":
        return True, None
    try:
        import redis.asyncio as redis

        client = redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
        acquired = await client.set(f"knowass:cron:{name}", "1", nx=True, ex=ttl_seconds)
        return bool(acquired), client
    except Exception as exc:  # noqa: BLE001
        logger.warning("cron lock unavailable, running anyway: %s", exc)
        return True, None


async def sync_documents(ctx: dict) -> dict:
    """Refresh due collector documents (called by the arq cron)."""
    if not settings.sync_enabled:
        return {"ok": True, "skipped": "sync disabled"}
    acquired, lock_client = await _acquire_cron_lock("sync_documents")
    if not acquired:
        return {"ok": True, "skipped": "another replica holds the lock"}
    try:
        return await _sync_documents()
    finally:
        if lock_client is not None:
            await lock_client.aclose()


async def _sync_documents() -> dict:
    now = utcnow()
    async with SessionLocal() as db:
        result = await db.execute(
            select(Document)
            .where(
                Document.sync_enabled.is_(True),
                Document.source_config.is_not(None),
                or_(Document.next_sync_at.is_(None), Document.next_sync_at <= now),
            )
            .order_by(Document.next_sync_at.asc().nullsfirst())
            .limit(settings.sync_batch_size)
        )
        documents = list(result.scalars())
        refreshed = 0
        failed = 0
        for document in documents:
            config = dict(document.source_config or {})
            source_type = str(config.get("source_type") or document.source_type)
            url = str(config.get("url") or document.source_uri or "")
            options = dict(config.get("options") or {})
            interval = max(
                settings.sync_min_interval_minutes,
                int(document.sync_interval_minutes or settings.sync_min_interval_minutes),
            )
            document.next_sync_at = now + timedelta(minutes=interval)
            if not source_type or not url:
                continue
            try:
                collected = await collect(source_type, url, options)
                links = await db.execute(
                    select(WorkspaceDocument).where(
                        WorkspaceDocument.document_id == document.id
                    )
                )
                refreshed_links = 0
                for link in links.scalars():
                    workspace = await db.get(Workspace, link.workspace_id)
                    if workspace is None:
                        continue
                    await refresh_collected(
                        db,
                        document=document,
                        collected=collected,
                        workspace=workspace,
                        async_mode=False,
                    )
                    refreshed_links += 1
                if refreshed_links == 0:
                    document.last_synced_at = now
                refreshed += 1
            except Exception as exc:  # noqa: BLE001 - isolate one broken source
                failed += 1
                logger.warning("scheduled sync failed document=%s: %s", document.id, exc)
                document.doc_metadata = {
                    **(document.doc_metadata or {}),
                    "last_sync_error": str(exc)[:1000],
                }
            await db.commit()
        return {"ok": True, "refreshed": refreshed, "failed": failed}


async def cleanup_audit(ctx: dict) -> dict:
    acquired, lock_client = await _acquire_cron_lock("cleanup_audit")
    if not acquired:
        return {"ok": True, "skipped": "another replica holds the lock"}
    try:
        return await _cleanup_audit()
    finally:
        if lock_client is not None:
            await lock_client.aclose()


async def _cleanup_audit() -> dict:
    cutoff = utcnow() - timedelta(days=max(1, settings.audit_retention_days))
    async with SessionLocal() as db:
        result = await db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
        await db.commit()
        return {"ok": True, "deleted": int(result.rowcount or 0)}


async def cleanup_retention(ctx: dict) -> dict:
    """Delete expired workspace links, orphan documents and old chat images."""
    acquired, lock_client = await _acquire_cron_lock("cleanup_retention")
    if not acquired:
        return {"ok": True, "skipped": "another replica holds the lock"}
    try:
        return await _cleanup_retention()
    finally:
        if lock_client is not None:
            await lock_client.aclose()


async def _cleanup_retention() -> dict:
    now = utcnow()
    deleted_links = 0
    deleted_documents = 0
    deleted_uploads = 0
    async with SessionLocal() as db:
        workspaces = (await db.execute(select(Workspace))).scalars()
        for workspace in workspaces:
            if not workspace.retention_days:
                continue
            cutoff = now - timedelta(days=int(workspace.retention_days))
            links = (
                await db.execute(
                    select(WorkspaceDocument).where(
                        WorkspaceDocument.workspace_id == workspace.id,
                        WorkspaceDocument.created_at < cutoff,
                    )
                )
            ).scalars()
            for link in links:
                document_id = link.document_id
                await db.delete(link)
                deleted_links += 1
                remaining = await db.scalar(
                    select(func.count(WorkspaceDocument.id)).where(
                        WorkspaceDocument.document_id == document_id
                    )
                )
                if not remaining:
                    document = await db.get(Document, document_id)
                    if document is not None:
                        await db.delete(document)
                        deleted_documents += 1
        upload_cutoff = now - timedelta(days=30)
        old_uploads = list(
            (
                await db.execute(
                    select(ChatUpload).where(ChatUpload.created_at < upload_cutoff)
                )
            ).scalars()
        )
        for upload in old_uploads:
            try:
                Path(upload.storage_path).unlink(missing_ok=True)
            except OSError:
                logger.warning("could not remove chat image %s", upload.storage_path)
        if old_uploads:
            await db.execute(
                delete(ChatUpload).where(
                    ChatUpload.id.in_([upload.id for upload in old_uploads])
                )
            )
        deleted_uploads = len(old_uploads)
        await db.commit()
        return {
            "ok": True,
            "links": deleted_links,
            "documents": deleted_documents,
            "chat_uploads": deleted_uploads,
        }
