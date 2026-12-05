from __future__ import annotations

import io

import httpx
import pytest
from app.providers.base import ChatResult

from tests.conftest import auth, register


class FlowFakeLLM:
    model = "flow-fake"
    prompts: list[str] = []

    async def chat(self, messages, **kwargs):
        del kwargs
        type(self).prompts = [str(message.content) for message in messages]
        return ChatResult(content="流程答案：七天内可退款。", model=self.model)


def _nodes() -> list[dict]:
    return [
        {"id": "s", "type": "start", "title": "开始", "config": {}},
        {"id": "r", "type": "retrieve", "title": "检索", "config": {"top_n": 3}},
        {
            "id": "l",
            "type": "llm",
            "title": "回答",
            "config": {"prompt": "问题：{{question}}\n资料：{{context}}"},
        },
        {"id": "e", "type": "end", "title": "结束", "config": {}},
    ]


def _edges() -> list[dict]:
    return [
        {"source": "s", "target": "r"},
        {"source": "r", "target": "l"},
        {"source": "l", "target": "e"},
    ]


async def _workspace(client: httpx.AsyncClient, token: str) -> str:
    resp = await client.post(
        "/api/v1/workspaces", json={"name": "flow"}, headers=auth(token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _with_document(client: httpx.AsyncClient, token: str, workspace_id: str) -> None:
    await client.patch(
        f"/api/v1/workspaces/{workspace_id}",
        json={"similarity_threshold": 0.0, "chunk_size": 300, "chunk_overlap": 30},
        headers=auth(token),
    )
    upload = await client.post(
        "/api/v1/documents/upload",
        files={"file": ("policy.txt", io.BytesIO(b"refund policy: within seven days"), "text/plain")},
        headers=auth(token),
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]
    embed = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        json={"document_id": document_id, "async_mode": False},
        headers=auth(token),
    )
    assert embed.status_code == 202, embed.text


@pytest.mark.asyncio
async def test_flow_crud_and_run(client, monkeypatch):
    monkeypatch.setattr("app.services.flow_service.build_llm", lambda config: FlowFakeLLM())
    token = await register(client, "flow-user")
    workspace_id = await _workspace(client, token)
    await _with_document(client, token, workspace_id)

    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "退款问答", "description": "检索后回答", "nodes": _nodes(), "edges": _edges()},
        headers=auth(token),
    )
    assert created.status_code == 201, created.text
    flow = created.json()
    assert [node["type"] for node in flow["nodes"]] == ["start", "retrieve", "llm", "end"]

    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/flows", headers=auth(token)
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    run = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow['id']}/run",
        json={"question": "退款期限是多久？"},
        headers=auth(token),
    )
    assert run.status_code == 200, run.text
    result = run.json()
    assert "七天内" in result["answer"]
    assert [step["type"] for step in result["steps"]] == ["start", "retrieve", "llm", "end"]
    assert result["citations"], "retrieval node should surface citations"
    assert "refund policy" in FlowFakeLLM.prompts[0]

    updated = await client.put(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow['id']}",
        json={
            "name": "停用流程",
            "description": "",
            "nodes": _nodes(),
            "edges": _edges(),
            "enabled": False,
        },
        headers=auth(token),
    )
    assert updated.status_code == 200
    disabled_run = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow['id']}/run",
        json={"question": "退款期限是多久？"},
        headers=auth(token),
    )
    assert disabled_run.status_code == 422


@pytest.mark.asyncio
async def test_flow_validation_rejects_bad_graph(client, monkeypatch):
    monkeypatch.setattr("app.services.flow_service.build_llm", lambda config: FlowFakeLLM())
    token = await register(client, "flow-bad")
    workspace_id = await _workspace(client, token)
    resp = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "坏流程", "nodes": [{"id": "s", "type": "start", "config": {}}], "edges": []},
        headers=auth(token),
    )
    assert resp.status_code == 422
    assert "end" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_flow_run_records_thread_messages(client, monkeypatch):
    monkeypatch.setattr("app.services.flow_service.build_llm", lambda config: FlowFakeLLM())
    token = await register(client, "flow-user")
    workspace_id = await _workspace(client, token)
    await _with_document(client, token, workspace_id)
    thread = await client.post(
        f"/api/v1/workspaces/{workspace_id}/threads",
        json={"title": "流程"},
        headers=auth(token),
    )
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "可对话流程", "nodes": _nodes(), "edges": _edges()},
        headers=auth(token),
    )
    flow_id = created.json()["id"]
    run = await client.post(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/run",
        json={"question": "退款期限是多久？", "thread_id": thread.json()["id"]},
        headers=auth(token),
    )
    assert run.status_code == 200, run.text
    messages = await client.get(
        f"/api/v1/workspaces/{workspace_id}/threads/{thread.json()['id']}/messages",
        headers=auth(token),
    )
    assert messages.status_code == 200, messages.text
    roles = [(m["role"], m["mode"]) for m in messages.json()]
    assert ("user", "flow") in roles
    assert ("assistant", "flow") in roles
