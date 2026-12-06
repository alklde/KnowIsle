from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import require_admin
from app.core.metrics import metrics
from app.db.models import User
from app.db.session import get_db
from app.schemas.schemas import HealthOut

router = APIRouter(tags=["system"])

VERSION = "0.1.0"


@router.get("/health", response_model=HealthOut)
async def health(db: AsyncSession = Depends(get_db)) -> HealthOut:
    components: dict[str, str] = {}

    try:
        await db.execute(text("SELECT 1"))
        components["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["database"] = f"error: {exc}"

    try:
        import redis.asyncio as redis

        client = redis.from_url(settings.redis_url)
        await client.ping()
        await client.aclose()
        components["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["redis"] = f"error: {exc}"

    try:
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{settings.qdrant_url.rstrip('/')}/collections")
            resp.raise_for_status()
        components["qdrant"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["qdrant"] = f"error: {exc}"

    try:
        base = settings.llm_base_url.rstrip("/")
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{base}/models")
            resp.raise_for_status()
        components["llm"] = "ok"
    except Exception as exc:  # noqa: BLE001
        components["llm"] = f"error: {exc}"

    status_value = "ok" if all(v == "ok" for v in components.values()) else "degraded"
    return HealthOut(status=status_value, version=VERSION, components=components)


@router.get("/health/live")
async def liveness() -> dict:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(db: AsyncSession = Depends(get_db)) -> dict:
    errors: dict[str, str] = {}
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        errors["database"] = str(exc)
    try:
        import redis.asyncio as redis

        client = redis.from_url(settings.redis_url)
        await client.ping()
        await client.aclose()
    except Exception as exc:  # noqa: BLE001
        errors["redis"] = str(exc)
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            resp = await client.get(f"{settings.qdrant_url.rstrip('/')}/collections")
            resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        errors["qdrant"] = str(exc)
    if errors:
        return {"status": "not_ready", "errors": errors}
    return {"status": "ready"}


@router.get("/version")
async def version() -> dict:
    return {"name": settings.app_name, "version": VERSION, "env": settings.app_env}


@router.get("/system/metrics")
async def system_metrics(_: User = Depends(require_admin)) -> dict:
    """进程内请求指标；多副本部署时每个副本各自统计。"""

    return metrics.snapshot()
