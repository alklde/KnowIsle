from __future__ import annotations

import json

import httpx
from app.providers.base import ChatResult

from tests.conftest import auth, register


class CapturingLLM:
    model = "capture-llm"
    system_prompts: list[str] = []

    async def stream(self, messages, **kwargs):
        del kwargs
        type(self).system_prompts = [
            str(message.content)
            for message in messages
            if getattr(message, "role", "") == "system"
        ]
        from app.providers.base import ChatDelta

        yield ChatDelta(delta="收到。[来源 1]")

    async def chat(self, messages, **kwargs):
        del kwargs
        if "记忆整理器" in str(messages[0].content):
            return ChatResult(
                content=json.dumps(
                    [
                        {
                            "content": "用户偏好中文回答",
                            "kind": "preference",
                            "importance": 0.8,
                        }
                    ],
                    ensure_ascii=False,
                ),
                model="capture-llm",
            )
        return ChatResult(content="ok", model="capture-llm")


async def _workspace(client: httpx.AsyncClient, token: str, name: str = "mem") -> str:
    resp = await client.post(
        "/api/v1/workspaces", json={"name": name}, headers=auth(token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_memory_crud(client):
    token = await register(client, "memcrud")
    workspace_id = await _workspace(client, token)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/memories",
        json={"content": "退款期限是七天", "kind": "fact", "importance": 0.9},
        headers=auth(token),
    )
    assert created.status_code == 201, created.text
    memory = created.json()
    assert memory["kind"] == "fact"

    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/memories", headers=auth(token)
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [memory["id"]]

    deleted = await client.delete(
        f"/api/v1/workspaces/{workspace_id}/memories/{memory['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 204
    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/memories", headers=auth(token)
    )
    assert listed.json() == []


async def test_chat_injects_relevant_memory(client, monkeypatch):
    token = await register(client, "memchat")
    workspace_id = await _workspace(client, token)
    question = "退款期限是七天"
    await client.post(
        f"/api/v1/workspaces/{workspace_id}/memories",
        json={"content": question, "kind": "fact"},
        headers=auth(token),
    )
    thread = await client.post(
        f"/api/v1/workspaces/{workspace_id}/threads",
        json={"title": "t"},
        headers=auth(token),
    )
    thread_id = thread.json()["id"]

    CapturingLLM.system_prompts = []
    monkeypatch.setattr("app.services.chat.build_llm", lambda config: CapturingLLM())

    resp = await client.post(
        f"/api/v1/workspaces/{workspace_id}/threads/{thread_id}/chat",
        json={"message": question, "mode": "chat"},
        headers=auth(token),
    )
    assert resp.status_code == 200, resp.text
    assert any("长期记忆" in prompt and question in prompt for prompt in CapturingLLM.system_prompts)


async def test_reflect_dedupes_and_creates(client, monkeypatch):
    token = await register(client, "memreflect")
    workspace_id = await _workspace(client, token)
    thread = await client.post(
        f"/api/v1/workspaces/{workspace_id}/threads",
        json={"title": "t"},
        headers=auth(token),
    )
    thread_id = thread.json()["id"]

    class ReflectLLM(CapturingLLM):
        async def chat(self, messages, **kwargs):
            return ChatResult(
                content="```json\n"
                + json.dumps(
                    [
                        {"content": "用户偏好中文回答", "kind": "preference", "importance": 0.8},
                        {"content": "用户偏好中文回答", "kind": "preference", "importance": 0.8},
                    ],
                    ensure_ascii=False,
                )
                + "\n```",
                model="reflect",
            )

    monkeypatch.setattr("app.services.chat.build_llm", lambda config: CapturingLLM())
    monkeypatch.setattr("app.services.memory_service.build_llm", lambda config: ReflectLLM())
    await client.post(
        f"/api/v1/workspaces/{workspace_id}/threads/{thread_id}/chat",
        json={"message": "你好", "mode": "chat"},
        headers=auth(token),
    )

    first = await client.post(
        f"/api/v1/workspaces/{workspace_id}/memories/reflect",
        json={"thread_id": thread_id},
        headers=auth(token),
    )
    assert first.status_code == 200, first.text
    assert [item["content"] for item in first.json()] == ["用户偏好中文回答"]

    second = await client.post(
        f"/api/v1/workspaces/{workspace_id}/memories/reflect",
        json={"thread_id": thread_id},
        headers=auth(token),
    )
    assert second.status_code == 200
    assert second.json() == []
