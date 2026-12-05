from __future__ import annotations

from arq.connections import RedisSettings

from app.core.config import settings
from app.core.logging import setup_logging
from app.workers.tasks import ingest_document


async def startup(ctx: dict) -> None:
    setup_logging()


class WorkerSettings:
    functions = [ingest_document]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 2
    job_timeout = 1800
    keep_result = 3600
