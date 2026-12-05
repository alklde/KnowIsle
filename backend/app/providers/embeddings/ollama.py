from __future__ import annotations

import httpx

from app.core.logging import get_logger
from app.providers.base import EmbeddingProvider

logger = get_logger(__name__)


class OllamaEmbedding(EmbeddingProvider):
    def __init__(
        self,
        base_url: str,
        model: str,
        dim: int = 768,
        batch_size: int = 16,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dim = dim
        self.batch_size = max(1, batch_size)
        self.timeout = timeout
        self.name = f"ollama:{model}"

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start : start + self.batch_size]
                try:
                    resp = await client.post(
                        f"{self.base_url}/api/embed",
                        json={"model": self.model, "input": batch},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    embeddings = data.get("embeddings") or []
                    if len(embeddings) != len(batch):
                        raise ValueError("embedding count mismatch")
                    out.extend(embeddings)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("batch embed failed, falling back to single: %s", exc)
                    for text in batch:
                        out.append(await self._embed_single(client, text))
        return out

    async def _embed_single(self, client: httpx.AsyncClient, text: str) -> list[float]:
        resp = await client.post(
            f"{self.base_url}/api/embeddings",
            json={"model": self.model, "prompt": text},
        )
        resp.raise_for_status()
        data = resp.json()
        embedding = data.get("embedding")
        if not embedding:
            raise RuntimeError("ollama returned an empty embedding")
        return embedding

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list ollama models: %s", exc)
            return []
