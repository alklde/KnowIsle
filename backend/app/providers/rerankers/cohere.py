from __future__ import annotations

from typing import Any

import httpx

from app.core.logging import get_logger
from app.providers.base import Reranker, SearchHit

logger = get_logger(__name__)

DEFAULT_BASE_URL = "https://api.cohere.com/v2"


class CohereReranker(Reranker):
    """Cohere Rerank API (v2)."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "rerank-v3.5",
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        **_: Any,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout

    async def rerank(
        self, query: str, hits: list[SearchHit], top_n: int | None = None
    ) -> list[SearchHit]:
        if not hits:
            return []
        limit = top_n or len(hits)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        documents = [hit.text or "" for hit in hits]
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/rerank",
                    headers=headers,
                    json={
                        "model": self.model,
                        "query": query,
                        "documents": documents,
                        "top_n": min(limit, len(documents)),
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("cohere rerank failed, fallback to original order: %s", exc)
            return hits[:limit]
        ranked: list[SearchHit] = []
        for item in data.get("results") or []:
            index = int(item.get("index", -1))
            if index < 0 or index >= len(hits):
                continue
            score = float(item.get("relevance_score", 0.0))
            payload = dict(hits[index].payload)
            payload["rerank_score"] = score
            ranked.append(SearchHit(id=hits[index].id, score=score, payload=payload))
        return ranked[:limit] or hits[:limit]
