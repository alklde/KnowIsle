from __future__ import annotations

from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.core.logging import get_logger
from app.providers.base import SearchHit, VectorPoint, VectorStore
from app.providers.lexical import bm25_rank

logger = get_logger(__name__)

MAX_LEXICAL_SCAN = 5000


def _build_filter(filters: dict[str, Any] | None) -> Filter | None:
    if not filters:
        return None
    conditions = [
        FieldCondition(key=key, match=MatchValue(value=value))
        for key, value in filters.items()
    ]
    return Filter(must=conditions)


class QdrantVectorStore(VectorStore):
    def __init__(self, url: str, api_key: str = "", timeout: float = 30.0) -> None:
        self._client = AsyncQdrantClient(
            url=url,
            api_key=api_key or None,
            timeout=timeout,
            check_compatibility=False,
        )

    async def _exists(self, name: str) -> bool:
        try:
            return await self._client.collection_exists(name)
        except AttributeError:  # older client
            collections = await self._client.get_collections()
            return any(c.name == name for c in collections.collections)

    async def ensure_collection(self, name: str, dim: int) -> None:
        if await self._exists(name):
            return
        try:
            await self._client.create_collection(
                collection_name=name,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
        except Exception:  # noqa: BLE001
            # Another worker may have created it between the existence check and create.
            if not await self._exists(name):
                raise
            return
        logger.info("created qdrant collection %s (dim=%s)", name, dim)

    async def upsert(self, name: str, points: list[VectorPoint]) -> None:
        if not points:
            return
        await self._client.upsert(
            collection_name=name,
            points=[
                PointStruct(id=p.id, vector=p.vector, payload=p.payload) for p in points
            ],
        )

    async def _query(
        self,
        name: str,
        vector: list[float],
        top_k: int,
        query_filter: Filter | None,
        score_threshold: float | None,
    ) -> list[Any]:
        try:
            response = await self._client.query_points(
                collection_name=name,
                query=vector,
                limit=top_k,
                query_filter=query_filter,
                score_threshold=score_threshold,
                with_payload=True,
            )
            return list(response.points)
        except AttributeError:
            return await self._client.search(
                collection_name=name,
                query_vector=vector,
                limit=top_k,
                query_filter=query_filter,
                score_threshold=score_threshold,
                with_payload=True,
            )

    async def search(
        self,
        name: str,
        vector: list[float],
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchHit]:
        if not await self._exists(name):
            return []
        try:
            points = await self._query(
                name, vector, top_k, _build_filter(filters), score_threshold
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("qdrant search failed on %s: %s", name, exc)
            return []
        return [
            SearchHit(id=str(p.id), score=float(p.score), payload=dict(p.payload or {}))
            for p in points
        ]

    async def keyword_search(
        self,
        name: str,
        query: str,
        *,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        if not await self._exists(name):
            return []
        query_filter = _build_filter(filters)
        hits: list[SearchHit] = []
        offset = None
        try:
            while len(hits) < MAX_LEXICAL_SCAN:
                records, offset = await self._client.scroll(
                    collection_name=name,
                    scroll_filter=query_filter,
                    limit=256,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                for record in records:
                    hits.append(
                        SearchHit(
                            id=str(record.id),
                            score=0.0,
                            payload=dict(record.payload or {}),
                        )
                    )
                if offset is None:
                    break
        except Exception as exc:  # noqa: BLE001
            logger.warning("qdrant keyword scan failed on %s: %s", name, exc)
            return []
        if offset is not None:
            logger.warning(
                "keyword scan truncated at %s points for collection %s", len(hits), name
            )
        return bm25_rank(query, hits, top_k)

    async def delete(self, name: str, filters: dict[str, Any]) -> None:
        if not await self._exists(name):
            return
        query_filter = _build_filter(filters)
        if query_filter is None:
            return
        await self._client.delete(
            collection_name=name, points_selector=FilterSelector(filter=query_filter)
        )

    async def delete_collection(self, name: str) -> None:
        if await self._exists(name):
            await self._client.delete_collection(name)

    async def count(self, name: str) -> int:
        if not await self._exists(name):
            return 0
        result = await self._client.count(collection_name=name, exact=True)
        return int(result.count)

    async def close(self) -> None:
        await self._client.close()
