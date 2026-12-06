from __future__ import annotations

from arq import cron
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.logging import setup_logging
from app.workers.tasks import (
    cleanup_audit,
    cleanup_retention,
    ingest_document,
    sync_documents,
)


async def startup(ctx: dict) -> None:
    setup_logging()


async def shutdown(ctx: dict) -> None:
    pass


class WorkerSettings:
    functions = [ingest_document, sync_documents, cleanup_audit, cleanup_retention]
    cron_jobs = [
        cron(sync_documents, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
        cron(cleanup_audit, hour={3}, minute={10}),
        cron(cleanup_retention, hour={3}, minute={30}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 4
    job_timeout = 1800
    max_tries = 3
    retry_jobs = True
    keep_result = 3600
