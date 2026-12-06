from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChatMessage:
    role: str
    content: str | list[dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return {"role": self.role, "content": self.content}

    def text(self) -> str:
        if isinstance(self.content, str):
            return self.content
        return "\n".join(
            str(block.get("text") or "")
            for block in self.content
            if isinstance(block, dict) and block.get("type") == "text"
        )


@dataclass
class ChatResult:
    content: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class ChatDelta:
    delta: str = ""
    done: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLMProvider(ABC):
    @abstractmethod
    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ChatResult: ...

    @abstractmethod
    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatDelta]: ...

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ToolChatResult:
        raise NotImplementedError("tool calling is not supported by this provider")

    async def list_models(self) -> list[str]:
        return []


class EmbeddingProvider(ABC):
    name: str = "embedding"
    dim: int = 768

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed_documents([text])
        return vectors[0]

    async def list_models(self) -> list[str]:
        return []


@dataclass
class VectorPoint:
    id: str
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchHit:
    id: str
    score: float
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return str(self.payload.get("text", ""))


class VectorStore(ABC):
    @abstractmethod
    async def ensure_collection(self, name: str, dim: int) -> None: ...

    @abstractmethod
    async def upsert(self, name: str, points: list[VectorPoint]) -> None: ...

    @abstractmethod
    async def search(
        self,
        name: str,
        vector: list[float],
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchHit]: ...

    @abstractmethod
    async def keyword_search(
        self,
        name: str,
        query: str,
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]: ...

    @abstractmethod
    async def delete(self, name: str, filters: dict[str, Any]) -> None: ...

    @abstractmethod
    async def delete_collection(self, name: str) -> None: ...

    @abstractmethod
    async def count(self, name: str) -> int: ...


class Reranker(ABC):
    @abstractmethod
    async def rerank(
        self, query: str, hits: list[SearchHit], top_n: int | None = None
    ) -> list[SearchHit]: ...
