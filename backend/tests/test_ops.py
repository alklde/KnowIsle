from __future__ import annotations

import httpx
import pytest
from app.core.config import settings
from app.core.metrics import metrics
from app.core.ratelimit import limiter

from tests.conftest import register


async def test_metrics_endpoint_is_admin_only_and_records_requests(
    client: httpx.AsyncClient,
) -> None:
    metrics.reset()
    await client.get("/api/v1/health")

    admin = await register(client, "metrics-admin")  # 首个用户自动成为 admin
    member = await register(client, "metrics-user")
    denied = await client.get(
        "/api/v1/system/metrics", headers={"Authorization": f"Bearer {member}"}
    )
    assert denied.status_code == 403

    response = await client.get(
        "/api/v1/system/metrics", headers={"Authorization": f"Bearer {admin}"}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["requests_total"] >= 3
    assert data["requests_by_status"].get("2xx", 0) >= 1
    assert data["top_paths"]
    assert data["avg_latency_ms"] >= 0


async def test_upload_rate_limit_returns_429(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    limiter.reset()
    monkeypatch.setattr(settings, "rate_limit_upload_per_minute", 1)
    token = await register(client, "ratelimit-user")
    headers = {"Authorization": f"Bearer {token}"}

    first = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("note.txt", b"hello", "text/plain")},
        headers=headers,
    )
    assert first.status_code == 201, first.text

    second = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("note2.txt", b"hello again", "text/plain")},
        headers=headers,
    )
    assert second.status_code == 429
    assert int(second.headers["Retry-After"]) >= 1
    assert "请求过于频繁" in second.json()["detail"]


async def test_workspace_retrieval_tuning_roundtrip(client: httpx.AsyncClient) -> None:
    token = await register(client, "tuning-user")
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post(
        "/api/v1/workspaces", json={"name": "调参"}, headers=headers
    )
    assert created.status_code == 201, created.text
    ws_id = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        json={
            "hybrid_enabled": True,
            "hybrid_dense_weight": 0.9,
            "hybrid_keyword_weight": 0.1,
            "rerank_candidates": 30,
        },
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["hybrid_dense_weight"] == 0.9
    assert patched.json()["hybrid_keyword_weight"] == 0.1
    assert patched.json()["rerank_candidates"] == 30

    invalid = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        json={"hybrid_dense_weight": 1.5},
        headers=headers,
    )
    assert invalid.status_code == 422
