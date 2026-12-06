from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import JOBS
from app.db.models import Job


def utcnow() -> datetime:
    return datetime.now(UTC)


async def get_or_create_job(
    db: AsyncSession,
    *,
    job_type: str,
    payload: dict,
    dedupe_key: str | None = None,
    max_attempts: int = 3,
) -> Job:
    if dedupe_key:
        result = await db.execute(select(Job).where(Job.dedupe_key == dedupe_key))
        existing = result.scalar_one_or_none()
        if existing is not None:
            return existing
    job = Job(
        type=job_type,
        status="queued",
        payload=payload,
        dedupe_key=dedupe_key,
        attempts=0,
        max_attempts=max_attempts,
    )
    db.add(job)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        result = await db.execute(select(Job).where(Job.dedupe_key == dedupe_key))
        existing = result.scalar_one_or_none()
        if existing is None:
            raise
        return existing
    await db.refresh(job)
    return job


async def mark_running(db: AsyncSession, job: Job, attempt: int) -> None:
    job.status = "running"
    job.attempts = max(1, attempt)
    job.error = ""
    await db.commit()


async def mark_succeeded(db: AsyncSession, job: Job, result: dict) -> None:
    job.status = "completed"
    job.result = result
    job.error = ""
    job.finished_at = utcnow()
    job.next_retry_at = None
    await db.commit()
    JOBS.labels(type=job.type, status="completed").inc()


async def mark_failed(
    db: AsyncSession,
    job: Job,
    error: str,
    *,
    retryable: bool = True,
    base_delay_seconds: int = 60,
) -> bool:
    """Persist a failure and return True when another attempt is allowed."""
    can_retry = retryable and int(job.attempts or 0) < int(job.max_attempts or 1)
    job.error = error[:4000]
    if can_retry:
        delay = base_delay_seconds * (2 ** max(0, int(job.attempts or 1) - 1))
        job.status = "retrying"
        job.next_retry_at = utcnow() + timedelta(seconds=delay)
    else:
        job.status = "failed"
        job.finished_at = utcnow()
        job.next_retry_at = None
        JOBS.labels(type=job.type, status="failed").inc()
    await db.commit()
    return can_retry
