from __future__ import annotations

import httpx

from app.core.logging import get_logger
from app.providers.base import EmbeddingProvider

logger = get_logger(__name__)


class OpenAICompatibleEmbedding(EmbeddingProvider):
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        dim: int = 768,
        batch_size: int = 16,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.dim = dim
        self.batch_size = max(1, batch_size)
        self.timeout = timeout
        self.name = f"openai:{model}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                resp = await client.post(
                    f"{self.base_url}/embeddings",
                    headers=self._headers(),
                    json={"model": self.model, "input": batch},
                )
                resp.raise_for_status()
                data = resp.json()
                rows = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                out.extend(row["embedding"] for row in rows)
        return out

    async def list_models(self) -> list[str]:
        return []
