from __future__ import annotations

import httpx
import pytest
from app.providers.base import ChatDelta, ChatResult, ToolCall, ToolChatResult

from tests.conftest import auth, register


class FakeLLM:
    model = "fake-llm"

    async def stream(self, messages, **kwargs):
        del messages, kwargs
        yield ChatDelta(delta="根据资料，")
        yield ChatDelta(delta="答案是 42。[来源 1]")
        yield ChatDelta(done=True, prompt_tokens=20, completion_tokens=8)

    async def chat(self, messages, **kwargs):
        del messages, kwargs
        return ChatResult(content="答案 42", model="fake-llm")

    async def chat_tools(self, messages, tools, **kwargs):
        del messages, tools, kwargs
        return ToolChatResult(content="agent answer", model="fake-llm")

    async def list_models(self):
        return ["fake-llm"]


class ToolThenAnswerLLM(FakeLLM):
    def __init__(self):
        self.calls = 0

    async def chat_tools(self, messages, tools, **kwargs):
        del messages, tools, kwargs
        self.calls += 1
        if self.calls == 1:
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id="call-1",
                        name="search_workspace_documents",
                        arguments={"query": "退款"},
                    )
                ],
                model="fake-agent",
            )
        return ToolChatResult(content="最终答案：42", model="fake-agent")


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr("app.services.chat.build_llm", lambda config: FakeLLM())
    monkeypatch.setattr("app.services.agent_service.build_llm", lambda config: FakeLLM())


async def test_rag_end_to_end(client: httpx.AsyncClient, fake_llm):
    token = await register(client, "alice")
    headers = auth(token)

    ws_resp = await client.post(
        "/api/v1/workspaces", json={"name": "测试知识库"}, headers=headers
    )
    assert ws_resp.status_code == 201, ws_resp.text
    workspace = ws_resp.json()
    ws_id = workspace["id"]

    patch = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        json={
            "similarity_threshold": 0.0,
            "chunk_size": 300,
            "chunk_overlap": 30,
            "hybrid_enabled": True,
        },
        headers=headers,
    )
    assert patch.status_code == 200, patch.text

    content = (
        "退款政策说明：购买后七天内可以申请退款，请提供订单号。"
        "超过七天则无法退款，但可以联系客服协商。"
    ).encode()
    upload = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("policy.txt", content, "text/plain")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    document = upload.json()

    embed = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents",
        json={"document_id": document["id"], "async_mode": False},
        headers=headers,
    )
    assert embed.status_code == 202, embed.text
    assert embed.json()["status"] == "embedded"
    assert embed.json()["chunk_count"] >= 1

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "退款"}, headers=headers
    )
    assert thread.status_code == 201
    thread_id = thread.json()["id"]

    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={
            "message": "退款政策是什么？",
            "mode": "query",
            "attachments": [document["id"]],
        },
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert "42" in body["answer"]
    assert body["citations"], "expected citations from the embedded document"

    messages = await client.get(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/messages", headers=headers
    )
    assert messages.status_code == 200
    payload = messages.json()
    assert [m["role"] for m in payload] == ["user", "assistant"]
    assert payload[0]["attachments"] == [document["id"]]


async def test_workspace_isolation(client: httpx.AsyncClient):
    token_a = await register(client, "owner")
    ws = await client.post(
        "/api/v1/workspaces", json={"name": "私有"}, headers=auth(token_a)
    )
    ws_id = ws.json()["id"]

    token_b = await register(client, "stranger")
    resp = await client.get(f"/api/v1/workspaces/{ws_id}", headers=auth(token_b))
    assert resp.status_code == 403

    me = await client.get("/api/v1/auth/me", headers=auth(token_b))
    stranger_id = me.json()["id"]

    added = await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        json={"username": "stranger", "role": "member"},
        headers=auth(token_a),
    )
    assert added.status_code == 200, added.text
    assert added.json()["user_id"] == stranger_id

    shared = await client.get(f"/api/v1/workspaces/{ws_id}", headers=auth(token_b))
    assert shared.status_code == 200

    removed = await client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{stranger_id}", headers=auth(token_a)
    )
    assert removed.status_code == 204
    denied = await client.get(f"/api/v1/workspaces/{ws_id}", headers=auth(token_b))
    assert denied.status_code == 403


async def test_unauthenticated_rejected(client: httpx.AsyncClient):
    resp = await client.get("/api/v1/workspaces")
    assert resp.status_code == 401


async def test_upload_rejects_unknown_extension(client: httpx.AsyncClient):
    token = await register(client, "bob")
    resp = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        headers=auth(token),
    )
    assert resp.status_code == 400


async def test_api_key_lifecycle(client: httpx.AsyncClient):
    token = await register(client, "carol")
    headers = auth(token)

    created = await client.post(
        "/api/v1/auth/api-keys", json={"name": "ci"}, headers=headers
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["key"].startswith(payload["prefix"])

    me = await client.get("/api/v1/auth/me", headers={"X-API-Key": payload["key"]})
    assert me.status_code == 200
    assert me.json()["username"] == "carol"

    listed = await client.get("/api/v1/auth/api-keys", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    deleted = await client.delete(
        f"/api/v1/auth/api-keys/{payload['id']}", headers=headers
    )
    assert deleted.status_code == 204

    me_after = await client.get("/api/v1/auth/me", headers={"X-API-Key": payload["key"]})
    assert me_after.status_code == 401


async def test_agent_routes_bootstrap(client: httpx.AsyncClient):
    token = await register(client, "dave")
    headers = auth(token)
    ws = await client.post(
        "/api/v1/workspaces", json={"name": "agent"}, headers=headers
    )
    ws_id = ws.json()["id"]

    tools = await client.get(f"/api/v1/workspaces/{ws_id}/agent/tools", headers=headers)
    assert tools.status_code == 200
    names = {item["name"] for item in tools.json()}
    assert "search_workspace_documents" in names

    runs = await client.get("/api/v1/agent/runs", headers=headers)
    assert runs.status_code == 200
    assert runs.json() == []


async def test_settings_and_health(client: httpx.AsyncClient, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.redis_url", "redis://127.0.0.1:1/0")
    monkeypatch.setattr("app.core.config.settings.qdrant_url", "http://127.0.0.1:1")
    monkeypatch.setattr("app.core.config.settings.llm_base_url", "http://127.0.0.1:1/v1")
    token = await register(client, "erin")
    headers = auth(token)

    providers = await client.get("/api/v1/settings/providers", headers=headers)
    assert providers.status_code == 200
    body = providers.json()
    assert body["scope"] == "global"
    assert body["llm"]["provider"] == "openai_compatible"
    assert body["embedding"]["model"] == "nomic-embed-text"

    health = await client.get("/api/v1/health")
    assert health.status_code == 200
    assert "status" in health.json()


async def test_agent_tool_run_and_replay(client: httpx.AsyncClient, monkeypatch):
    monkeypatch.setattr(
        "app.services.agent_service.build_llm", lambda config: ToolThenAnswerLLM()
    )
    token = await register(client, "frank")
    headers = auth(token)
    ws = await client.post("/api/v1/workspaces", json={"name": "agent2"}, headers=headers)
    ws_id = ws.json()["id"]
    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "agent"}, headers=headers
    )
    thread_id = thread.json()["id"]

    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "agent"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert "42" in body["answer"]
    run_id = body["run_id"]

    run = await client.get(f"/api/v1/agent/runs/{run_id}", headers=headers)
    assert run.status_code == 200, run.text
    detail = run.json()
    assert detail["status"] == "completed"
    assert len(detail["steps"]) == 1
    assert detail["steps"][0]["name"] == "search_workspace_documents"
    assert isinstance(detail["steps"][0]["output"], str)

    runs = await client.get("/api/v1/agent/runs", headers=headers)
    assert runs.status_code == 200, runs.text
    assert len(runs.json()) == 1


async def test_stream_chat_sse(client: httpx.AsyncClient, fake_llm):
    token = await register(client, "gina")
    headers = auth(token)
    ws = await client.post(
        "/api/v1/workspaces", json={"name": "sse"}, headers=headers
    )
    ws_id = ws.json()["id"]
    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "sse"}, headers=headers
    )
    thread_id = thread.json()["id"]

    chunks: list[str] = []
    async with client.stream(
        "POST",
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/stream-chat",
        json={"message": "你好", "mode": "chat"},
        headers=headers,
    ) as resp:
        assert resp.status_code == 200, await resp.aread()
        assert resp.headers.get("X-Request-ID")
        async for chunk in resp.aiter_text():
            chunks.append(chunk)
    body = "".join(chunks)
    assert "event: meta" in body
    assert "event: token" in body
    assert "event: done" in body
    assert "42" in body
