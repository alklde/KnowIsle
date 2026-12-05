from __future__ import annotations

import pytest
from app.providers.base import ChatResult

from tests.conftest import auth, register


class FakeEmbedLLM:
    model = "fake-embed"

    async def chat(self, messages, **kwargs):
        assert any("refund" in m.content for m in messages)
        return ChatResult(content="挂件答案：七天内可退款。[来源 1]", model=self.model)


@pytest.fixture
def fake_embed_llm(monkeypatch):
    monkeypatch.setattr(
        "app.services.embed_service.build_llm", lambda config: FakeEmbedLLM()
    )


async def test_embed_widget_lifecycle(client, fake_embed_llm):
    token = await register(client, "embed-owner")
    me = await client.get("/api/v1/auth/me", headers=auth(token))
    user_id = me.json()["id"]
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"name": "嵌入站"},
        headers=auth(token),
    )
    ws = workspace.json()
    base = f"/api/v1/workspaces/{ws['id']}"
    patched = await client.patch(
        base, json={"similarity_threshold": 0}, headers=auth(token)
    )
    assert patched.status_code == 200, patched.text

    settings = await client.get(f"{base}/embed", headers=auth(token))
    assert settings.status_code == 200, settings.text
    assert settings.json()["enabled"] is False

    enabled = await client.put(
        f"{base}/embed", json={"enabled": True}, headers=auth(token)
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["enabled"] is True

    rotated = await client.post(f"{base}/embed/rotate", headers=auth(token))
    assert rotated.status_code == 200, rotated.text
    key = rotated.json()["key"]
    assert key.startswith("ka_embed_")
    assert "widget.js" in rotated.json()["snippet"]

    script = await client.get("/api/v1/embed/widget.js")
    assert script.status_code == 200
    assert "attachShadow" in script.text

    config = await client.get(f"/api/v1/embed/{key}/config")
    assert config.status_code == 200
    assert config.json()["name"] == "嵌入站"

    upload = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("refund.txt", b"refund policy: within seven days", "text/plain")},
        headers=auth(token),
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]
    embedded = await client.post(
        f"{base}/documents",
        json={"document_id": document_id, "async_mode": False},
        headers=auth(token),
    )
    assert embedded.status_code == 202, embedded.text

    answer = await client.post(
        f"/api/v1/embed/{key}/chat",
        json={"message": "退款期限是多久？", "session_id": user_id},
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert "七天内" in body["answer"]
    assert body["citations"]

    bad = await client.post(
        "/api/v1/embed/ka_embed_invalid/chat", json={"message": "你好"}
    )
    assert bad.status_code == 404

    disabled = await client.put(
        f"{base}/embed", json={"enabled": False}, headers=auth(token)
    )
    assert disabled.status_code == 200
    after = await client.get(f"/api/v1/embed/{key}/config")
    assert after.status_code == 404
