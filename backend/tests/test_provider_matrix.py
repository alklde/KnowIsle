from __future__ import annotations

import importlib.util
from typing import Any

import httpx
import pytest
from app.providers.base import ChatMessage, SearchHit
from app.providers.embeddings.cohere import CohereEmbedding
from app.providers.embeddings.gemini import GeminiEmbedding
from app.providers.llm.anthropic import AnthropicLLM, convert_messages
from app.providers.llm.azure_openai import AzureOpenAILLM
from app.providers.llm.gemini import GeminiLLM
from app.providers.registry import (
    build_embedding,
    build_llm,
    build_reranker,
    build_vectorstore,
)
from app.providers.rerankers.cohere import CohereReranker

from tests.conftest import register


def _patch_transport(
    monkeypatch: pytest.MonkeyPatch,
    handler,
) -> None:
    transport = httpx.MockTransport(handler)
    base = httpx.AsyncClient

    class TransportedClient(base):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", TransportedClient)


def test_convert_messages_maps_tool_calls_and_results() -> None:
    system, converted = convert_messages(
        [
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "退款政策？"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "tool-1",
                        "function": {
                            "name": "search_workspace_documents",
                            "arguments": '{"query": "退款"}',
                        },
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "tool-1", "content": "30 天"},
        ]
    )
    assert system == "be brief"
    assert converted[0]["role"] == "user"
    assert converted[1]["content"][0]["type"] == "tool_use"
    assert converted[1]["content"][0]["input"] == {"query": "退款"}
    assert converted[2]["content"][0]["tool_use_id"] == "tool-1"


async def test_anthropic_chat_parses_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-api-key")
        return httpx.Response(
            200,
            json={
                "model": "claude-test",
                "content": [{"type": "text", "text": "你好"}],
                "usage": {"input_tokens": 3, "output_tokens": 2},
            },
        )

    _patch_transport(monkeypatch, handler)
    llm = AnthropicLLM(api_key="sk-ant", model="claude-test")
    result = await llm.chat([ChatMessage(role="user", content="hi")])
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["key"] == "sk-ant"
    assert result.content == "你好"
    assert result.prompt_tokens == 3


async def test_gemini_chat_tools_parses_function_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "generateContent" in str(request.url)
        assert "key=test-key" in str(request.url)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "查一下"},
                                {
                                    "functionCall": {
                                        "name": "search_workspace_documents",
                                        "args": {"query": "退款"},
                                    }
                                },
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
            },
        )

    _patch_transport(monkeypatch, handler)
    llm = GeminiLLM(api_key="test-key", model="gemini-test")
    result = await llm.chat_tools(
        [{"role": "user", "content": "查退款"}],
        [
            {
                "type": "function",
                "function": {
                    "name": "search_workspace_documents",
                    "description": "search",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )
    assert result.content == "查一下"
    assert result.tool_calls[0].name == "search_workspace_documents"
    assert result.tool_calls[0].arguments == {"query": "退款"}


async def test_cohere_embedding_and_reranker(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embed"):
            return httpx.Response(200, json={"embeddings": {"float": [[0.1, 0.2, 0.3]]}})
        if request.url.path.endswith("/rerank"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"index": 1, "relevance_score": 0.9},
                        {"index": 0, "relevance_score": 0.2},
                    ]
                },
            )
        return httpx.Response(404)

    _patch_transport(monkeypatch, handler)
    embedder = CohereEmbedding(api_key="k", model="embed-multilingual-v3.0", dim=3)
    assert await embedder.embed_query("hi") == [0.1, 0.2, 0.3]

    reranker = CohereReranker(api_key="k", model="rerank-test")
    hits = [
        SearchHit(id="a", score=0.5, payload={"text": "甲"}),
        SearchHit(id="b", score=0.4, payload={"text": "乙"}),
    ]
    ranked = await reranker.rerank("q", hits, 2)
    assert [hit.id for hit in ranked] == ["b", "a"]
    assert ranked[0].payload["rerank_score"] == 0.9


async def test_gemini_embedding_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(":batchEmbedContents")
        return httpx.Response(
            200, json={"embeddings": [{"values": [0.5, 0.6]}]}
        )

    _patch_transport(monkeypatch, handler)
    embedder = GeminiEmbedding(api_key="k", model="text-embedding-test", dim=2)
    assert await embedder.embed_documents(["hello"]) == [[0.5, 0.6]]


def test_registry_builds_provider_matrix() -> None:
    assert isinstance(
        build_llm({"provider": "anthropic", "api_key": "k", "model": "claude"}),
        AnthropicLLM,
    )
    assert isinstance(
        build_llm({"provider": "gemini", "api_key": "k", "model": "gem"}),
        GeminiLLM,
    )
    assert isinstance(
        build_llm(
            {
                "provider": "azure_openai",
                "base_url": "https://demo.openai.azure.com",
                "api_key": "k",
                "model": "deployment",
                "api_version": "2024-10-21",
            }
        ),
        AzureOpenAILLM,
    )
    assert isinstance(
        build_embedding({"provider": "cohere", "api_key": "k", "model": "embed"}),
        CohereEmbedding,
    )
    assert isinstance(
        build_embedding({"provider": "gemini", "api_key": "k", "model": "embed"}),
        GeminiEmbedding,
    )
    assert isinstance(
        build_reranker({"provider": "cohere", "api_key": "k", "model": "rerank"}),
        CohereReranker,
    )
    if importlib.util.find_spec("chromadb") is None:
        with pytest.raises(RuntimeError, match="chromadb"):
            build_vectorstore({"provider": "chroma", "url": "http://localhost:8000"})
    else:
        build_vectorstore({"provider": "chroma", "url": "http://localhost:8000"})


async def test_provider_catalog_endpoint(client) -> None:
    token = await register(client, "matrix-user")
    resp = await client.get(
        "/api/v1/settings/providers/catalog",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    providers = resp.json()["providers"]
    assert {
        "openai_compatible",
        "ollama",
        "anthropic",
        "gemini",
        "azure_openai",
        "deepseek",
    } <= {item["id"] for item in providers["llm"]}
    assert {"cohere", "gemini", "hashing"} <= {
        item["id"] for item in providers["embedding"]
    }
    assert {"qdrant", "chroma", "memory"} <= {
        item["id"] for item in providers["vectorstore"]
    }
    assert {"none", "bge", "cohere"} <= {item["id"] for item in providers["reranker"]}
