from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.logging import get_logger, setup_logging
from app.core.metrics import (
    CONTENT_TYPE_LATEST,
    HTTP_IN_PROGRESS,
    metrics,
    prometheus_payload,
)
from app.db.init_db import ensure_admin
from app.db.session import SessionLocal

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        async with SessionLocal() as db:
            await ensure_admin(db)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "skipping admin bootstrap (database may not be migrated yet): %s", exc
        )
    logger.info("%s started (env=%s)", settings.app_name, settings.app_env)
    yield
    logger.info("%s stopped", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Private knowledge assistant inspired by AnythingLLM",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_host_list())

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    started = time.perf_counter()
    HTTP_IN_PROGRESS.labels(method=request.method).inc()
    try:
        response = await call_next(request)
    except Exception:
        metrics.record(request.method, request.url.path, 500, (time.perf_counter() - started) * 1000)
        raise
    finally:
        HTTP_IN_PROGRESS.labels(method=request.method).dec()
    elapsed_ms = (time.perf_counter() - started) * 1000
    metrics.record(request.method, request.url.path, response.status_code, elapsed_ms)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "%s %s -> %s (%.1fms) rid=%s",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
        request_id,
    )
    return response


if settings.metrics_enabled:

    @app.get(settings.metrics_path, include_in_schema=False)
    async def prometheus_metrics(request: Request) -> Response:
        if settings.metrics_token:
            supplied = request.query_params.get("token") or ""
            authorization = request.headers.get("Authorization", "")
            if supplied != settings.metrics_token and authorization != (
                f"Bearer {settings.metrics_token}"
            ):
                return Response(status_code=status.HTTP_404_NOT_FOUND)
        return Response(prometheus_payload(), media_type=CONTENT_TYPE_LATEST)


@app.get("/")
async def root() -> dict:
    return {
        "name": settings.app_name,
        "version": "0.1.0",
        "docs": "/api/docs",
        "health": "/api/v1/health",
    }
