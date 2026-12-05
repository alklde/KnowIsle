from __future__ import annotations

import asyncio
from typing import Any

from app.core.logging import get_logger
from app.providers.base import Reranker, SearchHit

logger = get_logger(__name__)


class CrossEncoderReranker(Reranker):
    """Local cross-encoder reranker (e.g. BAAI/bge-reranker-base).

    Loaded lazily so the API starts fast and CPU-only deployments still work.
    """

    _model: Any = None

    def __init__(self, model_name: str = "BAAI/bge-reranker-base") -> None:
        self.model_name = model_name

    def _load(self) -> Any:
        if CrossEncoderReranker._model is None:
            from sentence_transformers import CrossEncoder

            CrossEncoderReranker._model = CrossEncoder(self.model_name)
        return CrossEncoderReranker._model

    def _score(self, query: str, texts: list[str]) -> list[float]:
        model = self._load()
        scores = model.predict([(query, text) for text in texts])
        return [float(s) for s in scores]

    async def rerank(
        self, query: str, hits: list[SearchHit], top_n: int | None = None
    ) -> list[SearchHit]:
        if not hits:
            return []
        try:
            scores = await asyncio.to_thread(self._score, query, [h.text for h in hits])
        except Exception as exc:  # noqa: BLE001
            logger.warning("reranker failed, falling back to original order: %s", exc)
            return hits[:top_n] if top_n else hits
        for hit, score in zip(hits, scores, strict=False):
            hit.payload["rerank_score"] = score
        hits.sort(key=lambda h: h.payload.get("rerank_score", 0.0), reverse=True)
        return hits[:top_n] if top_n else hits
