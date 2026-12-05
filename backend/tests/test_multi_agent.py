from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from app.providers.base import ChatDelta, ChatResult, ToolCall, ToolChatResult

from tests.conftest import auth, register


class MultiAgentFakeLLM:
    """调度 Agent 先委派资料研究员，再综合；资料研究员检索一次后作答。"""

    model = "multi-fake"

    def __init__(self) -> None:
        self.supervisor_calls = 0
        self.worker_calls = 0

    async def chat_tools(self, messages, tools, **kwargs):
        del tools, kwargs
        system = str(messages[0].get("content") or "")
        if "调度者" in system:
            self.supervisor_calls += 1
            if self.supervisor_calls == 1:
                return ToolChatResult(
                    tool_calls=[
                        ToolCall(
                            id="call-research",
                            name="delegate_research",
                            arguments={"task": "退款政策的时限和条件是什么"},
                        )
                    ],
                    model=self.model,
                    prompt_tokens=11,
                    completion_tokens=3,
                )
            return ToolChatResult(
                content="根据资料，购买后七天内可申请退款，并需要提供订单号。[来源 1]",
                model=self.model,
                prompt_tokens=11,
                completion_tokens=3,
            )

        self.worker_calls += 1
        if self.worker_calls == 1:
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id="call-search",
                        name="search_workspace_documents",
                        arguments={"query": "退款", "top_n": 2},
                    )
                ],
                model=self.model,
                prompt_tokens=11,
                completion_tokens=3,
            )
        return ToolChatResult(
            content="退款时限为七天，需要订单号。[来源 1]",
            model=self.model,
            prompt_tokens=11,
            completion_tokens=3,
        )

    async def stream(self, messages, **kwargs):
        del messages, kwargs
        yield ChatDelta(delta="multi answer", done=True)

    async def chat(self, messages, **kwargs):
        del messages, kwargs
        return ChatResult(content="multi fallback", model=self.model)

    async def list_models(self):
        return [self.model]


class RepeatedDelegationFakeLLM(MultiAgentFakeLLM):
    """连续两次委派同一任务，用于验证结果复用。"""

    async def chat_tools(self, messages, tools, **kwargs):
        system = str(messages[0].get("content") or "")
        if "调度者" not in system:
            return await super().chat_tools(messages, tools, **kwargs)
        self.supervisor_calls += 1
        if self.supervisor_calls <= 2:
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id=f"call-dup-{self.supervisor_calls}",
                        name="delegate_research",
                        arguments={"task": "退款政策"},
                    )
                ],
                model=self.model,
                prompt_tokens=11,
                completion_tokens=3,
            )
        return ToolChatResult(
            content="根据资料，七天内可退款。[来源 1]",
            model=self.model,
            prompt_tokens=11,
            completion_tokens=3,
        )


class SlowWorkerFakeLLM(MultiAgentFakeLLM):
    """子 Agent 的模型调用超时。"""

    async def chat_tools(self, messages, tools, **kwargs):
        del tools, kwargs
        system = str(messages[0].get("content") or "")
        if "调度者" in system:
            self.supervisor_calls += 1
            if self.supervisor_calls == 1:
                return ToolChatResult(
                    tool_calls=[
                        ToolCall(
                            id="call-slow",
                            name="delegate_research",
                            arguments={"task": "退款政策"},
                        )
                    ],
                    model=self.model,
                    prompt_tokens=11,
                    completion_tokens=3,
                )
            return ToolChatResult(
                content="子任务未成功，但可先说明：退款需在七天内申请。[来源 1]",
                model=self.model,
                prompt_tokens=11,
                completion_tokens=3,
            )
        self.worker_calls += 1
        await asyncio.sleep(0.6)
        return ToolChatResult(
            content="不应到达", model=self.model, prompt_tokens=11, completion_tokens=3
        )


@pytest.fixture
def dedupe_llm(monkeypatch):
    llm = RepeatedDelegationFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    return llm


@pytest.fixture
def slow_worker_llm(monkeypatch):
    monkeypatch.setattr("app.services.multi_agent_service.LLM_TIMEOUT_SECONDS", 0.1)
    llm = SlowWorkerFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    return llm


@pytest.fixture
def fake_multi_llm(monkeypatch):
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: MultiAgentFakeLLM()
    )


async def _prepare_workspace(client: httpx.AsyncClient, headers: dict) -> str:
    ws = await client.post(
        "/api/v1/workspaces", json={"name": "多 Agent 知识库"}, headers=headers
    )
    assert ws.status_code == 201, ws.text
    ws_id = ws.json()["id"]
    patch = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        json={"similarity_threshold": 0.0, "chunk_size": 300, "chunk_overlap": 30},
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
    return ws_id


async def test_multi_agent_flow_and_trace(
    client: httpx.AsyncClient, fake_multi_llm
):
    token = await register(client, "multi")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads",
        json={"title": "多 Agent"},
        headers=headers,
    )
    assert thread.status_code == 201
    thread_id = thread.json()["id"]

    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策是什么？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert "七天内" in body["answer"]
    assert body["citations"], "资料研究员的检索结果应合并进最终引用"
    assert body["citations"][0]["source_id"] == 1
    run_id = body["run_id"]

    run = await client.get(f"/api/v1/agent/runs/{run_id}", headers=headers)
    assert run.status_code == 200, run.text
    detail = run.json()
    assert detail["status"] == "completed"
    assert detail["mode"] == "multi"
    step_types = {step["step_type"] for step in detail["steps"]}
    assert {"tool_call", "delegation", "synthesis"} <= step_types
    names = {step["name"] for step in detail["steps"]}
    assert "researcher:search_workspace_documents" in names
    assert "researcher" in names
    assert "supervisor" in names

    messages = await client.get(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/messages", headers=headers
    )
    assert messages.status_code == 200
    payload = messages.json()
    assert [m["role"] for m in payload] == ["user", "assistant"]
    assert payload[0]["mode"] == "multi"
    assert payload[1]["mode"] == "multi"
    assert payload[1]["citations"]
    # 两次调度 + 两次子 Agent 调用，每次 11 prompt / 3 completion
    assert payload[1]["prompt_tokens"] >= 40
    assert payload[1]["completion_tokens"] == 12


async def test_multi_agent_sse_events(client: httpx.AsyncClient, fake_multi_llm):
    token = await register(client, "multi-sse")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "sse"}, headers=headers
    )
    thread_id = thread.json()["id"]

    chunks: list[str] = []
    async with client.stream(
        "POST",
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/stream-chat",
        json={"message": "退款政策是什么？", "mode": "multi"},
        headers=headers,
    ) as resp:
        assert resp.status_code == 200, await resp.aread()
        async for chunk in resp.aiter_text():
            chunks.append(chunk)

    raw = "".join(chunks)
    assert "event: meta" in raw
    assert '"mode": "multi"' in raw
    assert "event: agent" in raw
    assert '"agent": "researcher"' in raw
    assert "event: tool" in raw
    assert '"name": "search_workspace_documents"' in raw
    assert "event: citations" in raw
    assert "event: done" in raw


async def test_multi_agent_mode_recorded_in_agent_run(
    client: httpx.AsyncClient, fake_multi_llm
):
    token = await register(client, "multi-runs")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "runs"}, headers=headers
    )
    thread_id = thread.json()["id"]
    await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策是什么？", "mode": "multi"},
        headers=headers,
    )

    runs = await client.get("/api/v1/agent/runs", headers=headers)
    assert runs.status_code == 200
    assert len(runs.json()) == 1
    assert len(runs.json()[0]["steps"]) >= 3
    assert json.dumps(runs.json()[0]["steps"], ensure_ascii=False)


async def test_duplicate_delegation_reuses_result(
    client: httpx.AsyncClient, dedupe_llm
):
    token = await register(client, "multi-dedupe")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "dedupe"}, headers=headers
    )
    thread_id = thread.json()["id"]

    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策是什么？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    assert "七天内" in chat.json()["answer"]
    assert dedupe_llm.supervisor_calls == 3
    # 相同委派只真正执行一次：工具调用 + 结论共 2 次 worker 模型调用
    assert dedupe_llm.worker_calls == 2

    run = await client.get(f"/api/v1/agent/runs/{chat.json()['run_id']}", headers=headers)
    steps = run.json()["steps"]
    delegations = [step for step in steps if step["step_type"] == "delegation"]
    assert len(delegations) == 2
    assert delegations[0]["payload"].get("cached") is None
    assert delegations[1]["payload"]["cached"] is True
    assert delegations[1]["output"]["cached"] is True


async def test_worker_timeout_is_isolated(
    client: httpx.AsyncClient, slow_worker_llm
):
    token = await register(client, "multi-timeout")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "timeout"}, headers=headers
    )
    thread_id = thread.json()["id"]

    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策是什么？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert "七天内" in body["answer"]
    assert slow_worker_llm.worker_calls == 1

    run = await client.get(f"/api/v1/agent/runs/{body['run_id']}", headers=headers)
    detail = run.json()
    assert detail["status"] == "completed"
    delegation = next(
        step for step in detail["steps"] if step["step_type"] == "delegation"
    )
    assert "超时" in delegation["output"]["answer"]


async def _patch_workspace(
    client: httpx.AsyncClient, ws_id: str, headers: dict, **fields
) -> None:
    response = await client.patch(
        f"/api/v1/workspaces/{ws_id}", json=fields, headers=headers
    )
    assert response.status_code == 200, response.text


class ParallelDelegationFakeLLM:
    """一次返回两个委派，两个 Worker 必须在 barrier 会合才算并行。"""

    model = "parallel-fake"

    def __init__(self) -> None:
        self.supervisor_calls = 0
        self.worker_calls = 0
        self.barrier = asyncio.Barrier(2)

    async def chat_tools(self, messages, tools, **kwargs):
        del tools, kwargs
        system = str(messages[0].get("content") or "")
        if "调度者" in system:
            self.supervisor_calls += 1
            if self.supervisor_calls == 1:
                return ToolChatResult(
                    tool_calls=[
                        ToolCall(
                            id="call-a",
                            name="delegate_research",
                            arguments={"task": "退款时限"},
                        ),
                        ToolCall(
                            id="call-b",
                            name="delegate_research",
                            arguments={"task": "退款条件"},
                        ),
                    ],
                    model=self.model,
                    prompt_tokens=5,
                    completion_tokens=2,
                )
            return ToolChatResult(
                content="并行结论：七天内可退款。[来源 1]",
                model=self.model,
                prompt_tokens=5,
                completion_tokens=2,
            )

        self.worker_calls += 1
        if self.worker_calls <= 2:
            await asyncio.wait_for(self.barrier.wait(), timeout=2)
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id=f"search-{self.worker_calls}",
                        name="search_workspace_documents",
                        arguments={"query": "退款", "top_n": 1},
                    )
                ],
                model=self.model,
                prompt_tokens=5,
                completion_tokens=2,
            )
        return ToolChatResult(
            content=f"子结论 {self.worker_calls}。[来源 1]",
            model=self.model,
            prompt_tokens=5,
            completion_tokens=2,
        )

    async def chat(self, messages, **kwargs):
        del messages, kwargs
        return ChatResult(content="fallback", model=self.model)


class ModelSpyLLM(MultiAgentFakeLLM):
    def __init__(self, model: str) -> None:
        super().__init__()
        self.model = model


class ReviewFakeLLM(MultiAgentFakeLLM):
    """审稿 Agent 返回修订稿。"""

    async def chat(self, messages, **kwargs):
        del kwargs
        system = str(getattr(messages[0], "content", "") or "")
        if "审稿" in system:
            return ChatResult(
                content=json.dumps(
                    {
                        "verdict": "revise",
                        "issue": "草稿缺少来源编号",
                        "answer": "修订后的答案：七天内可退款。[来源 1]",
                    },
                    ensure_ascii=False,
                ),
                model=self.model,
            )
        return ChatResult(content="fallback", model=self.model)


class WebDelegateFakeLLM(MultiAgentFakeLLM):
    async def chat_tools(self, messages, tools, **kwargs):
        system = str(messages[0].get("content") or "")
        if "调度者" not in system:
            return await super().chat_tools(messages, tools, **kwargs)
        self.supervisor_calls += 1
        if self.supervisor_calls == 1:
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id="call-web",
                        name="delegate_web",
                        arguments={
                            "url": "https://example.com/policy",
                            "question": "退款政策是什么",
                        },
                    )
                ],
                model=self.model,
                prompt_tokens=5,
                completion_tokens=2,
            )
        return ToolChatResult(
            content="当前工作区未启用网页采集，无法给出网页结论。",
            model=self.model,
            prompt_tokens=5,
            completion_tokens=2,
        )


class AlwaysDelegateFakeLLM(MultiAgentFakeLLM):
    async def chat_tools(self, messages, tools, **kwargs):
        system = str(messages[0].get("content") or "")
        if "调度者" in system:
            self.supervisor_calls += 1
            return ToolChatResult(
                tool_calls=[
                    ToolCall(
                        id=f"call-{self.supervisor_calls}",
                        name="delegate_research",
                        arguments={"task": f"任务 {self.supervisor_calls}"},
                    )
                ],
                model=self.model,
                prompt_tokens=5,
                completion_tokens=2,
            )
        return await super().chat_tools(messages, tools, **kwargs)


async def test_parallel_delegations_run_concurrently(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    llm = ParallelDelegationFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    token = await register(client, "multi-parallel")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "并行"}, headers=headers
    )
    thread_id = thread.json()["id"]
    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    assert "并行结论" in chat.json()["answer"]
    assert llm.worker_calls == 4, "两个 Worker 各应执行一次检索和一次作答"

    run = await client.get(
        f"/api/v1/agent/runs/{chat.json()['run_id']}", headers=headers
    )
    steps = run.json()["steps"]
    delegations = [s for s in steps if s["step_type"] == "delegation"]
    assert len(delegations) == 2
    assert {s["payload"]["task"] for s in delegations} == {"退款时限", "退款条件"}


async def test_worker_and_supervisor_models_can_override(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    seen: list[str] = []

    def factory(config):
        seen.append(config["model"])
        return ModelSpyLLM(config["model"])

    monkeypatch.setattr("app.services.multi_agent_service.build_llm", factory)
    token = await register(client, "multi-model")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    await _patch_workspace(
        client,
        ws_id,
        headers,
        agent_supervisor_model="super-model",
        agent_worker_model="worker-model",
    )

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "模型"}, headers=headers
    )
    thread_id = thread.json()["id"]
    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    assert "super-model" in seen and "worker-model" in seen
    messages = await client.get(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/messages", headers=headers
    )
    assert messages.json()[-1]["model"] == "super-model"


async def test_reviewer_revises_answer(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    llm = ReviewFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    token = await register(client, "multi-review")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    await _patch_workspace(client, ws_id, headers, agent_review_enabled=True)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "审稿"}, headers=headers
    )
    thread_id = thread.json()["id"]
    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    run = await client.get(
        f"/api/v1/agent/runs/{chat.json()['run_id']}", headers=headers
    )
    steps = run.json()["steps"]
    assert any(s["step_type"] == "review" and s["name"] == "reviewer" for s in steps)
    assert chat.json()["answer"] == "修订后的答案：七天内可退款。[来源 1]"


async def test_disabled_web_delegation_returns_error(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    llm = WebDelegateFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    token = await register(client, "multi-noweb")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    await _patch_workspace(client, ws_id, headers, agent_web_enabled=False)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "无网页"}, headers=headers
    )
    thread_id = thread.json()["id"]
    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    run = await client.get(
        f"/api/v1/agent/runs/{chat.json()['run_id']}", headers=headers
    )
    steps = run.json()["steps"]
    assert any(
        s["step_type"] == "delegation" and s["payload"].get("disabled") is True
        for s in steps
    )
    assert not any(
        s["step_type"] == "tool_call" and str(s["name"]).startswith("web:")
        for s in steps
    )


async def test_max_rounds_stops_supervisor(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    llm = AlwaysDelegateFakeLLM()
    monkeypatch.setattr(
        "app.services.multi_agent_service.build_llm", lambda config: llm
    )
    token = await register(client, "multi-rounds")
    headers = auth(token)
    ws_id = await _prepare_workspace(client, headers)
    await _patch_workspace(client, ws_id, headers, agent_max_rounds=1)

    thread = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads", json={"title": "轮数"}, headers=headers
    )
    thread_id = thread.json()["id"]
    chat = await client.post(
        f"/api/v1/workspaces/{ws_id}/threads/{thread_id}/chat",
        json={"message": "退款政策？", "mode": "multi"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    assert "最大委派轮数" in chat.json()["answer"]
    assert llm.supervisor_calls == 1
