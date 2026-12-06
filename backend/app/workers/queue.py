from __future__ import annotations

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.config import settings

_pool: ArqRedis | None = None


async def get_pool() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    return _pool


async def enqueue_ingest(
    workspace_id: str, document_id: str, content_hash: str = ""
) -> None:
    pool = await get_pool()
    # Include content hash so re-embedding an updated document is not deduped
    # against a previous successful job within arq's keep_result window.
    suffix = f":{content_hash[:12]}" if content_hash else ""
    await pool.enqueue_job(
        "ingest_document",
        workspace_id,
        document_id,
        _job_id=f"ingest:{workspace_id}:{document_id}{suffix}",
    )
