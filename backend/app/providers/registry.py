from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.providers.base import EmbeddingProvider, LLMProvider, Reranker, VectorStore
from app.providers.embeddings.cohere import CohereEmbedding
from app.providers.embeddings.gemini import GeminiEmbedding
from app.providers.embeddings.hashing import HashingEmbedding
from app.providers.embeddings.ollama import OllamaEmbedding
from app.providers.embeddings.openai_compatible import OpenAICompatibleEmbedding
from app.providers.llm.anthropic import AnthropicLLM
from app.providers.llm.azure_openai import AzureOpenAILLM
from app.providers.llm.gemini import GeminiLLM
from app.providers.llm.openai_compatible import OllamaLLM, OpenAICompatibleLLM
from app.providers.rerankers.cohere import CohereReranker
from app.providers.rerankers.cross_encoder import CrossEncoderReranker
from app.providers.rerankers.noop import NoopReranker
from app.providers.vectorstores.chroma import ChromaVectorStore
from app.providers.vectorstores.memory import InMemoryVectorStore
from app.providers.vectorstores.qdrant import QdrantVectorStore

# Reuse a single in-memory store per process (tests / demo mode).
_memory_store = InMemoryVectorStore()


def default_llm_config() -> dict[str, Any]:
    return {
        "provider": settings.llm_provider,
        "base_url": settings.llm_base_url,
        "model": settings.llm_model,
        "api_key": settings.llm_api_key,
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_tokens,
    }


def default_embedding_config() -> dict[str, Any]:
    return {
        "provider": settings.embedding_provider,
        "base_url": settings.embedding_base_url,
        "model": settings.embedding_model,
        "api_key": settings.embedding_api_key,
        "dim": settings.embedding_dim,
        "batch_size": settings.embedding_batch_size,
    }


def default_vectorstore_config() -> dict[str, Any]:
    return {
        "provider": settings.vectorstore_provider,
        "url": settings.qdrant_url,
        "api_key": settings.qdrant_api_key,
    }


def default_reranker_config() -> dict[str, Any]:
    return {
        "provider": settings.reranker_provider,
        "model": settings.reranker_model,
        "api_key": "",
        "base_url": "",
    }


def _pick_base_url(cfg: dict[str, Any], default: str) -> str:
    base_url = (cfg.get("base_url") or "").strip()
    if not base_url or base_url == settings.llm_base_url:
        return default
    return base_url


def _pick_embedding_base_url(cfg: dict[str, Any], default: str) -> str:
    base_url = (cfg.get("base_url") or "").strip()
    if not base_url or base_url == settings.embedding_base_url:
        return default
    return base_url


def build_llm(config: dict[str, Any] | None = None) -> LLMProvider:
    cfg = {**default_llm_config(), **(config or {})}
    provider = (cfg.get("provider") or "openai_compatible").lower()
    base_url = cfg.get("base_url") or settings.llm_base_url
    model = cfg.get("model") or settings.llm_model
    api_key = cfg.get("api_key") or ""
    temperature = float(cfg.get("temperature", settings.llm_temperature))
    max_tokens = int(cfg.get("max_tokens", settings.llm_max_tokens))
    timeout = float(cfg.get("timeout") or 120)

    if provider in {"ollama"}:
        return OllamaLLM(
            base_url=base_url,
            model=model,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    if provider in {"anthropic", "claude"}:
        return AnthropicLLM(
            base_url=_pick_base_url(cfg, "https://api.anthropic.com"),
            model=model,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            api_version=str(cfg.get("api_version") or "2023-06-01"),
        )
    if provider in {"gemini", "google"}:
        return GeminiLLM(
            base_url=_pick_base_url(
                cfg, "https://generativelanguage.googleapis.com/v1beta"
            ),
            model=model,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    if provider in {"azure_openai", "azure"}:
        return AzureOpenAILLM(
            base_url=cfg.get("base_url") or "",
            model=model,
            api_key=api_key,
            api_version=str(cfg.get("api_version") or "2024-10-21"),
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    if provider in {"deepseek"}:
        return OpenAICompatibleLLM(
            base_url=_pick_base_url(cfg, "https://api.deepseek.com/v1"),
            model=model,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    return OpenAICompatibleLLM(
        base_url=base_url,
        model=model,
        api_key=api_key,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def build_embedding(config: dict[str, Any] | None = None) -> EmbeddingProvider:
    cfg = {**default_embedding_config(), **(config or {})}
    provider = (cfg.get("provider") or "ollama").lower()
    model = cfg.get("model") or settings.embedding_model
    base_url = cfg.get("base_url") or settings.embedding_base_url
    api_key = cfg.get("api_key") or ""
    dim = int(cfg.get("dim") or settings.embedding_dim)
    batch_size = int(cfg.get("batch_size") or settings.embedding_batch_size)
    if provider in {"hashing", "offline", "mock"}:
        return HashingEmbedding(dim=dim)
    if provider == "openai_compatible":
        if not base_url.rstrip("/").endswith("/v1"):
            base_url = base_url.rstrip("/") + "/v1"
        return OpenAICompatibleEmbedding(
            base_url=base_url,
            model=model,
            api_key=api_key,
            dim=dim,
            batch_size=batch_size,
        )
    if provider == "cohere":
        return CohereEmbedding(
            api_key=api_key,
            model=model,
            dim=dim,
            batch_size=batch_size,
            base_url=_pick_embedding_base_url(cfg, "https://api.cohere.com/v2"),
        )
    if provider in {"gemini", "google"}:
        return GeminiEmbedding(
            base_url=_pick_embedding_base_url(
                cfg, "https://generativelanguage.googleapis.com/v1beta"
            ),
            model=model,
            api_key=api_key,
            dim=dim,
            batch_size=batch_size,
        )
    return OllamaEmbedding(
        base_url=base_url,
        model=model,
        dim=dim,
        batch_size=batch_size,
    )


def build_vectorstore(config: dict[str, Any] | None = None) -> VectorStore:
    cfg = {**default_vectorstore_config(), **(config or {})}
    provider = (cfg.get("provider") or "qdrant").lower()
    if provider in {"memory", "inmemory"}:
        return _memory_store
    url = cfg.get("url") or cfg.get("base_url") or settings.qdrant_url
    if provider == "chroma":
        if url == settings.qdrant_url:
            url = "http://localhost:8000"
        return ChromaVectorStore(url=url, api_key=cfg.get("api_key") or "")
    return QdrantVectorStore(
        url=url,
        api_key=cfg.get("api_key") or settings.qdrant_api_key,
    )


def build_reranker(config: dict[str, Any] | None = None) -> Reranker:
    cfg = {**default_reranker_config(), **(config or {})}
    provider = (cfg.get("provider") or "none").lower()
    if provider in {"bge", "cross_encoder", "sentence_transformers"}:
        return CrossEncoderReranker(model_name=cfg.get("model") or settings.reranker_model)
    if provider == "cohere":
        return CohereReranker(
            api_key=cfg.get("api_key") or "",
            model=cfg.get("model") or "rerank-v3.5",
            base_url=cfg.get("base_url") or "https://api.cohere.com/v2",
        )
    return NoopReranker()
