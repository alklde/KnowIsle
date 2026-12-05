from __future__ import annotations

from typing import Any

import httpx

from app.core.logging import get_logger
from app.providers.base import EmbeddingProvider

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://api.cohere.com/v2"


class CohereEmbedding(EmbeddingProvider):
    """Cohere Embed v3/v4 through the v2 embed endpoint."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "embed-multilingual-v3.0",
        dim: int = 1024,
        batch_size: int = 32,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        **_: Any,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.dim = dim
        self.batch_size = max(1, batch_size)
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout

    @property
    def name(self) -> str:
        return f"cohere:{self.model}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                resp = await client.post(
                    f"{self.base_url}/embed",
                    headers=self._headers(),
                    json={
                        "model": self.model,
                        "texts": batch,
                        "input_type": input_type,
                        "embedding_types": ["float"],
                        "truncate": "END",
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                embeddings = data.get("embeddings")
                if isinstance(embeddings, dict):
                    embeddings = embeddings.get("float") or []
                if len(embeddings or []) != len(batch):
                    raise ValueError("Cohere 返回的向量数量与输入不一致")
                vectors.extend([[float(value) for value in item] for item in embeddings])
        return vectors

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, "search_document")

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._embed([text], "search_query")
        return vectors[0]

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"{self.base_url}/models?page_size=100", headers=self._headers()
                )
                resp.raise_for_status()
                data = resp.json()
            return [
                item.get("name", "")
                for item in data.get("models", [])
                if item.get("name")
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list cohere models: %s", exc)
            return []
