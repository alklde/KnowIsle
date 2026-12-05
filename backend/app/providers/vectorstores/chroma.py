from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlparse

from app.core.logging import get_logger
from app.providers.base import SearchHit, VectorPoint, VectorStore

logger = get_logger(__name__)


def _clean_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in payload.items()
        if isinstance(value, (str, int, float, bool)) and value is not None
    }


class ChromaVectorStore(VectorStore):
    """ChromaDB adapter (HTTP server or persistent client).

    Metadata values are flattened to scalars because Chroma only supports
    primitive metadata types.
    """

    def __init__(
        self,
        url: str = "http://localhost:8000",
        api_key: str = "",
        **_: Any,
    ) -> None:
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "未安装 chromadb，请执行 pip install chromadb 后再选择 Chroma 向量库"
            ) from exc
        self._chromadb = chromadb
        parsed = urlparse(url or "http://localhost:8000")
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or (443 if parsed.scheme == "https" else 8000)
        self._ssl = parsed.scheme == "https"
        self._api_key = api_key

    def _client(self):  # noqa: ANN202
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return self._chromadb.HttpClient(
            host=self._host,
            port=self._port,
            ssl=self._ssl,
            headers=headers or None,
        )

    def _collection(self, name: str):  # noqa: ANN202
        return self._client().get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )

    async def ensure_collection(self, name: str, dim: int) -> None:
        def _ensure() -> None:
            collection = self._client().get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine"}
            )
            logger.debug("chroma collection ready: %s (dim=%d)", collection.name, dim)

        await asyncio.to_thread(_ensure)

    async def upsert(self, name: str, points: list[VectorPoint]) -> None:
        if not points:
            return

        def _upsert() -> None:
            collection = self._collection(name)
            collection.upsert(
                ids=[point.id for point in points],
                embeddings=[point.vector for point in points],
                metadatas=[_clean_metadata(point.payload) for point in points],
            )

        await asyncio.to_thread(_upsert)

    async def search(
        self,
        name: str,
        vector: list[float],
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchHit]:
        def _search() -> list[SearchHit]:
            collection = self._collection(name)
            result = collection.query(
                query_embeddings=[vector],
                n_results=top_k,
                where=filters or None,
                include=["metadatas", "distances"],
            )
            ids = (result.get("ids") or [[]])[0]
            metadatas = (result.get("metadatas") or [[]])[0]
            distances = (result.get("distances") or [[]])[0]
            hits: list[SearchHit] = []
            for index, point_id in enumerate(ids):
                distance = float(distances[index]) if index < len(distances) else 1.0
                score = max(0.0, 1.0 - distance)
                if score_threshold is not None and score < score_threshold:
                    continue
                payload = dict(metadatas[index] or {})
                hits.append(SearchHit(id=point_id, score=score, payload=payload))
            return hits

        return await asyncio.to_thread(_search)

    async def keyword_search(
        self,
        name: str,
        query: str,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        if not query.strip():
            return []

        def _keyword() -> list[SearchHit]:
            collection = self._collection(name)
            result = collection.get(
                where=filters or None,
                where_document={"$contains": query},
                limit=top_k,
                include=["metadatas", "documents"],
            )
            ids = result.get("ids") or []
            metadatas = result.get("metadatas") or []
            documents = result.get("documents") or []
            terms = {term for term in query.lower().split() if term}
            hits: list[SearchHit] = []
            for index, point_id in enumerate(ids):
                text = (documents[index] if index < len(documents) else "") or ""
                lowered = text.lower()
                overlap = sum(1 for term in terms if term in lowered)
                score = (0.5 + 0.5 * overlap / len(terms)) if terms else 1.0
                payload = dict(metadatas[index] or {})
                payload.setdefault("text", text)
                hits.append(SearchHit(id=point_id, score=score, payload=payload))
            return hits

        return await asyncio.to_thread(_keyword)

    async def delete(self, name: str, filters: dict[str, Any] | None = None) -> None:
        def _delete() -> None:
            collection = self._collection(name)
            if filters:
                collection.delete(where=filters)
                return
            ids = collection.get(include=[]).get("ids") or []
            if ids:
                collection.delete(ids=ids)

        await asyncio.to_thread(_delete)

    async def delete_collection(self, name: str) -> None:
        def _drop() -> None:
            try:
                self._client().delete_collection(name)
            except Exception as exc:  # noqa: BLE001
                logger.debug("failed to drop chroma collection %s: %s", name, exc)

        await asyncio.to_thread(_drop)

    async def count(self, name: str) -> int:
        def _count() -> int:
            return int(self._collection(name).count())

        return await asyncio.to_thread(_count)
