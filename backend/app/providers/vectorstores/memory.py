from __future__ import annotations

import math
from typing import Any

from app.providers.base import SearchHit, VectorPoint, VectorStore
from app.providers.lexical import bm25_rank


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class InMemoryVectorStore(VectorStore):
    def __init__(self) -> None:
        self._collections: dict[str, dict[str, VectorPoint]] = {}

    async def ensure_collection(self, name: str, dim: int) -> None:
        self._collections.setdefault(name, {})

    async def upsert(self, name: str, points: list[VectorPoint]) -> None:
        bucket = self._collections.setdefault(name, {})
        for point in points:
            bucket[point.id] = point

    async def search(
        self,
        name: str,
        vector: list[float],
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchHit]:
        bucket = self._collections.get(name, {})
        hits: list[SearchHit] = []
        for point in bucket.values():
            if filters and any(point.payload.get(k) != v for k, v in filters.items()):
                continue
            score = _cosine(vector, point.vector)
            if score_threshold is not None and score < score_threshold:
                continue
            hits.append(SearchHit(id=point.id, score=score, payload=point.payload))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]

    async def keyword_search(
        self,
        name: str,
        query: str,
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        bucket = self._collections.get(name, {})
        hits: list[SearchHit] = []
        for point in bucket.values():
            if filters and any(point.payload.get(k) != v for k, v in filters.items()):
                continue
            hits.append(SearchHit(id=point.id, score=0.0, payload=point.payload))
        return bm25_rank(query, hits, top_k)

    async def delete(self, name: str, filters: dict[str, Any]) -> None:
        bucket = self._collections.get(name, {})
        to_delete = [
            pid
            for pid, point in bucket.items()
            if all(point.payload.get(k) == v for k, v in filters.items())
        ]
        for pid in to_delete:
            bucket.pop(pid, None)

    async def delete_collection(self, name: str) -> None:
        self._collections.pop(name, None)

    async def count(self, name: str) -> int:
        return len(self._collections.get(name, {}))
