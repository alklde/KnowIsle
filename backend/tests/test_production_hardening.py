from __future__ import annotations

import base64

import pytest
from app.core.config import settings

from tests.conftest import auth, register


async def test_registration_can_be_closed(client, monkeypatch: pytest.MonkeyPatch) -> None:
    await register(client, "first-admin")
    monkeypatch.setattr(settings, "allow_registration", False)
    response = await client.post(
        "/api/v1/auth/register",
        json={"username": "late-user", "password": "pass1234"},
    )
    assert response.status_code == 403
    assert "registration is closed" in response.json()["detail"]


async def test_workspace_document_quota_is_enforced(client) -> None:
    token = await register(client, "quota-user")
    headers = auth(token)
    created = await client.post(
        "/api/v1/workspaces", json={"name": "配额库"}, headers=headers
    )
    assert created.status_code == 201, created.text
    workspace_id = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/workspaces/{workspace_id}",
        json={"max_documents": 1},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text

    documents = []
    for name in ("a.txt", "b.txt"):
        upload = await client.post(
            "/api/v1/documents/upload",
            files={"file": (name, b"hello quota", "text/plain")},
            headers=headers,
        )
        assert upload.status_code == 201, upload.text
        documents.append(upload.json()["id"])

    first = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        json={"document_id": documents[0], "async_mode": False},
        headers=headers,
    )
    assert first.status_code == 202, first.text

    second = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        json={"document_id": documents[1], "async_mode": False},
        headers=headers,
    )
    assert second.status_code == 409
    assert "quota" in second.json()["detail"]

    usage = await client.get(f"/api/v1/workspaces/{workspace_id}/usage", headers=headers)
    assert usage.status_code == 200, usage.text
    assert usage.json()["document_count"] == 1
    assert usage.json()["max_documents"] == 1


async def test_sync_requires_a_collected_source(client) -> None:
    token = await register(client, "sync-user")
    headers = auth(token)
    upload = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("plain.txt", b"plain text", "text/plain")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    response = await client.patch(
        f"/api/v1/documents/{document_id}/sync",
        json={"enabled": True, "interval_minutes": 60},
        headers=headers,
    )
    assert response.status_code == 400
    assert "source URL" in response.json()["detail"]


async def test_vision_upload_rejected_when_disabled(client, monkeypatch: pytest.MonkeyPatch) -> None:
    token = await register(client, "vision-user")
    monkeypatch.setattr(settings, "llm_vision_enabled", False)
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n0kAAAAASUVORK5CYII="
    )
    response = await client.post(
        "/api/v1/chat/uploads",
        files={"file": ("pixel.png", png, "image/png")},
        headers=auth(token),
    )
    assert response.status_code == 403
    assert "vision" in response.json()["detail"].lower()


async def test_prometheus_endpoint_requires_token(client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "metrics_token", "metrics-secret")
    denied = await client.get("/metrics")
    assert denied.status_code == 404
    allowed = await client.get(
        "/metrics", headers={"Authorization": "Bearer metrics-secret"}
    )
    assert allowed.status_code == 200
    assert "knowass_http_requests_total" in allowed.text


async def test_password_change_invalidates_old_tokens(client) -> None:
    token = await register(client, "rotate-user")
    headers = auth(token)
    changed = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "pass1234", "new_password": "newpass1234"},
        headers=headers,
    )
    assert changed.status_code == 204, changed.text
    old = await client.get("/api/v1/auth/me", headers=headers)
    assert old.status_code == 401
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "rotate-user", "password": "newpass1234"},
    )
    assert login.status_code == 200, login.text


async def test_api_key_scopes_are_enforced(client) -> None:
    token = await register(client, "scope-user")
    created = await client.post(
        "/api/v1/auth/api-keys",
        json={"name": "read-only", "scopes": ["read"]},
        headers=auth(token),
    )
    assert created.status_code == 201, created.text
    key = created.json()["key"]

    allowed = await client.get("/api/v1/workspaces", headers={"X-API-Key": key})
    assert allowed.status_code == 200
    denied = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("blocked.txt", b"nope", "text/plain")},
        headers={"X-API-Key": key},
    )
    assert denied.status_code == 403
    assert "documents" in denied.json()["detail"]
