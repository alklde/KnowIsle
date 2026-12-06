from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import sha256_hex
from app.core.logging import get_logger
from app.db.models import Document, User, Workspace, WorkspaceDocument
from app.parsers.chunker import chunk_document
from app.parsers.loader import SUPPORTED_EXTENSIONS, parse_file
from app.providers.base import VectorPoint
from app.providers.registry import build_embedding, build_vectorstore
from app.services.embedding_cache import EmbeddingCache
from app.services.provider_service import resolve_provider_configs

logger = get_logger(__name__)

MAX_TEXT_CHARS = 5_000_000


async def save_upload(
    db: AsyncSession,
    *,
    user: User,
    filename: str,
    mime: str,
    data: bytes,
) -> Document:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型: {suffix or '(无扩展名)'}")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise ValueError(f"文件超过大小限制 {settings.max_upload_mb}MB")
    if not data:
        raise ValueError("文件为空")

    content_hash = sha256_hex(data.decode("latin-1"))
    doc_id = str(uuid.uuid4())
    upload_dir = settings.upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{doc_id}{suffix}"
    path.write_bytes(data)

    document = Document(
        id=doc_id,
        title=Path(filename).stem,
        filename=filename,
        source_type="file",
        source_uri="",
        mime=mime,
        content_hash=content_hash,
        size_bytes=len(data),
        status="uploaded",
        storage_path=str(path),
        uploaded_by=user.id,
        doc_metadata={"extension": suffix},
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)
    return document


async def queue_embedding(
    db: AsyncSession,
    *,
    workspace: Workspace,
    document: Document,
    async_mode: bool = True,
) -> WorkspaceDocument:
    result = await db.execute(
        select(WorkspaceDocument).where(
            WorkspaceDocument.workspace_id == workspace.id,
            WorkspaceDocument.document_id == document.id,
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        link = WorkspaceDocument(
            workspace_id=workspace.id,
            document_id=document.id,
            status="pending",
        )
        db.add(link)
    else:
        link.status = "pending"
        link.error = None
    await db.commit()
    await db.refresh(link)

    if async_mode:
        try:
            from app.workers.queue import enqueue_ingest

            await enqueue_ingest(workspace.id, document.id, document.content_hash)
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to enqueue ingestion, running inline: %s", exc)
            await embed_document(db, workspace=workspace, document=document)
    else:
        await embed_document(db, workspace=workspace, document=document)
    return link


async def embed_document(
    db: AsyncSession,
    *,
    workspace: Workspace,
    document: Document,
) -> WorkspaceDocument:
    result = await db.execute(
        select(WorkspaceDocument).where(
            WorkspaceDocument.workspace_id == workspace.id,
            WorkspaceDocument.document_id == document.id,
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        link = WorkspaceDocument(workspace_id=workspace.id, document_id=document.id)
        db.add(link)

    link.status = "processing"
    link.error = None
    document.status = "parsing"
    await db.commit()

    try:
        path = Path(document.storage_path)
        if not path.exists():
            raise FileNotFoundError(f"source file missing: {path}")

        parsed = await parse_file(path, document.filename, document.mime)
        if parsed.is_empty():
            raise ValueError("; ".join(parsed.warnings) or "文档未提取到文本")

        text = parsed.text[:MAX_TEXT_CHARS]
        pages = parsed.pages or None
        if pages:
            pages = [p[:MAX_TEXT_CHARS] for p in pages]

        chunks = chunk_document(
            text,
            chunk_size=workspace.chunk_size,
            chunk_overlap=workspace.chunk_overlap,
            base_metadata={
                "document_id": document.id,
                "title": parsed.title or document.title,
                "source": document.filename,
            },
            pages=pages,
        )
        if not chunks:
            raise ValueError("分块结果为空")

        configs = await resolve_provider_configs(db, workspace.id)
        embedder = build_embedding(configs["embedding"])
        vectorstore = build_vectorstore(configs["vectorstore"])
        cache = EmbeddingCache(embedder.name)

        vectors: list[list[float] | None] = [cache.get(c.text) for c in chunks]
        missing = [i for i, v in enumerate(vectors) if v is None]
        if missing:
            embedded = await embedder.embed_documents([chunks[i].text for i in missing])
            for idx, vector in zip(missing, embedded, strict=False):
                vectors[idx] = vector
                cache.set(chunks[idx].text, vector)

        final_vectors = [v for v in vectors if v is not None]
        if not final_vectors:
            raise ValueError("embedding 结果为空")
        dim = len(final_vectors[0])
        collection = workspace.vector_collection
        await vectorstore.ensure_collection(collection, dim)

        room = workspace.id
        points: list[VectorPoint] = []
        for chunk, vector in zip(chunks, final_vectors, strict=False):
            point_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL, f"{room}:{document.id}:{chunk.index}"
                )
            )
            payload = {
                "text": chunk.text,
                "document_id": document.id,
                "workspace_id": workspace.id,
                "chunk_index": chunk.index,
                "title": parsed.title or document.title,
                "source": document.filename,
                "content_hash": document.content_hash,
            }
            if chunk.metadata.get("page"):
                payload["page"] = chunk.metadata["page"]
            if chunk.metadata.get("section"):
                payload["section"] = chunk.metadata["section"]
            points.append(VectorPoint(id=point_id, vector=vector, payload=payload))

        await vectorstore.delete(collection, {"document_id": document.id})
        await vectorstore.upsert(collection, points)

        link.status = "embedded"
        link.chunk_count = len(points)
        link.error = None
        link.embedded_at = datetime.now(UTC)
        document.status = "embedded"
        document.error = None
        document.title = parsed.title or document.title
        document.doc_metadata = {
            **(document.doc_metadata or {}),
            **parsed.metadata,
            "chunks": len(points),
            "warnings": parsed.warnings,
        }
        await db.commit()
        logger.info(
            "embedded document %s into workspace %s (%s chunks, dim=%s)",
            document.id,
            workspace.id,
            len(points),
            dim,
        )
        return link
    except Exception as exc:  # noqa: BLE001
        logger.exception("embedding failed for document %s", document.id)
        link.status = "failed"
        link.error = str(exc)[:1000]
        document.status = "failed"
        document.error = str(exc)[:1000]
        await db.commit()
        return link


async def remove_workspace_document(
    db: AsyncSession, workspace: Workspace, document_id: str
) -> None:
    configs = await resolve_provider_configs(db, workspace.id)
    vectorstore = build_vectorstore(configs["vectorstore"])
    try:
        await vectorstore.delete(workspace.vector_collection, {"document_id": document_id})
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to delete vectors for %s: %s", document_id, exc)

    result = await db.execute(
        select(WorkspaceDocument).where(
            WorkspaceDocument.workspace_id == workspace.id,
            WorkspaceDocument.document_id == document_id,
        )
    )
    link = result.scalar_one_or_none()
    if link is not None:
        await db.delete(link)
        await db.commit()


async def delete_document(db: AsyncSession, document: Document) -> None:
    result = await db.execute(
        select(WorkspaceDocument).where(WorkspaceDocument.document_id == document.id)
    )
    links = list(result.scalars())
    for link in links:
        ws_result = await db.execute(
            select(Workspace).where(Workspace.id == link.workspace_id)
        )
        workspace = ws_result.scalar_one_or_none()
        if workspace is None:
            continue
        configs = await resolve_provider_configs(db, workspace.id)
        vectorstore = build_vectorstore(configs["vectorstore"])
        try:
            await vectorstore.delete(
                workspace.vector_collection, {"document_id": document.id}
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to delete vectors for %s: %s", document.id, exc)

    path = Path(document.storage_path)
    if path.exists():
        try:
            path.unlink()
        except OSError:
            pass
    await db.delete(document)
    await db.commit()
