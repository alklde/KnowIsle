from __future__ import annotations

from app.providers.base import Reranker, SearchHit


class NoopReranker(Reranker):
    async def rerank(
        self, query: str, hits: list[SearchHit], top_n: int | None = None
    ) -> list[SearchHit]:
        return hits[:top_n] if top_n else hits
