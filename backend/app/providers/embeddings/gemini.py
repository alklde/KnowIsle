from __future__ import annotations

from typing import Any

import httpx

from app.core.logging import get_logger
from app.providers.base import EmbeddingProvider

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiEmbedding(EmbeddingProvider):
    """Google Gemini embedding models (``embedContent`` / ``batchEmbedContents``)."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = "text-embedding-004",
        api_key: str = "",
        dim: int = 768,
        batch_size: int = 16,
        timeout: float = 60.0,
        **_: Any,
    ) -> None:
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model
        self.api_key = api_key
        self.dim = dim
        self.batch_size = max(1, batch_size)
        self.timeout = timeout

    @property
    def name(self) -> str:
        return f"gemini:{self.model}"

    def _request(self, text: str) -> dict[str, Any]:
        return {
            "model": f"models/{self.model}",
            "content": {"parts": [{"text": text}]},
            "outputDimensionality": self.dim,
        }

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                payload = {"requests": [self._request(text) for text in batch]}
                resp = await client.post(
                    f"{self.base_url}/models/{self.model}:batchEmbedContents"
                    f"?key={self.api_key}",
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                embeddings = data.get("embeddings") or []
                if len(embeddings) != len(batch):
                    raise ValueError("Gemini 返回的向量数量与输入不一致")
                for item in embeddings:
                    vectors.append([float(value) for value in item.get("values") or []])
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/models/{self.model}:embedContent?key={self.api_key}",
                json=self._request(text),
            )
            resp.raise_for_status()
            data = resp.json()
        return [float(value) for value in (data.get("embedding") or {}).get("values") or []]

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.base_url}/models?key={self.api_key}")
                resp.raise_for_status()
                data = resp.json()
            return [
                item.get("name", "").removeprefix("models/")
                for item in data.get("models", [])
                if item.get("name")
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list gemini embedding models: %s", exc)
            return []
