from __future__ import annotations

import pytest
from app.collectors.base import CollectedDocument

from tests.conftest import register


@pytest.fixture
def collected() -> CollectedDocument:
    return CollectedDocument(
        title="示例网页",
        text="KnowAss 采集测试正文。" * 60,
        source_type="web",
        source_uri="https://example.com/docs",
        metadata={"content_type": "text/html"},
    )


async def test_collectors_endpoints_and_ingest(
    client,
    monkeypatch: pytest.MonkeyPatch,
    collected: CollectedDocument,
) -> None:
    async def fake_collect(
        source_type: str,
        url: str,
        options: dict | None = None,
        *,
        validate: bool = True,
    ) -> CollectedDocument:
        assert source_type == "web"
        return CollectedDocument(
            title=collected.title,
            text=collected.text,
            source_type=collected.source_type,
            source_uri=url,
            metadata=collected.metadata,
        )

    monkeypatch.setattr("app.api.v1.collectors.collect", fake_collect)

    token = await register(client, "collector-user")
    headers = {"Authorization": f"Bearer {token}"}

    workspace_resp = await client.post(
        "/api/v1/workspaces", json={"name": "采集知识库"}, headers=headers
    )
    assert workspace_resp.status_code == 201, workspace_resp.text
    workspace_id = workspace_resp.json()["id"]

    catalog_resp = await client.get("/api/v1/collectors", headers=headers)
    assert catalog_resp.status_code == 200
    assert {item["id"] for item in catalog_resp.json()} == {
        "web",
        "youtube",
        "github",
        "confluence",
        "rss",
        "sitemap",
        "gitlab",
    }

    preview_resp = await client.post(
        "/api/v1/collectors/preview",
        json={"source_type": "web", "url": "https://example.com/docs"},
        headers=headers,
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview = preview_resp.json()
    assert preview["title"] == "示例网页"
    assert preview["char_count"] == len(collected.text)

    ingest_resp = await client.post(
        "/api/v1/collectors/ingest",
        json={
            "source_type": "web",
            "url": "https://example.com/docs",
            "workspace_id": workspace_id,
            "async_mode": False,
        },
        headers=headers,
    )
    assert ingest_resp.status_code == 201, ingest_resp.text
    result = ingest_resp.json()
    assert result["deduplicated"] is False
    assert result["document"]["source_type"] == "web"
    assert result["link"]["status"] == "embedded"
    document_id = result["document"]["id"]

    again_resp = await client.post(
        "/api/v1/collectors/ingest",
        json={
            "source_type": "web",
            "url": "https://example.com/docs",
            "workspace_id": workspace_id,
            "async_mode": False,
        },
        headers=headers,
    )
    assert again_resp.status_code == 201, again_resp.text
    again = again_resp.json()
    assert again["deduplicated"] is True
    assert again["document"]["id"] == document_id

    docs_resp = await client.get(
        f"/api/v1/workspaces/{workspace_id}/documents", headers=headers
    )
    assert docs_resp.status_code == 200
    assert len(docs_resp.json()) == 1


async def test_collect_preview_without_login_returns_401(client) -> None:
    resp = await client.post(
        "/api/v1/collectors/preview",
        json={"source_type": "web", "url": "https://example.com"},
    )
    assert resp.status_code == 401
