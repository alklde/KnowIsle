from __future__ import annotations

import hashlib
import math
import re

from app.providers.base import EmbeddingProvider


class HashingEmbedding(EmbeddingProvider):
    """Deterministic offline embedding for tests and demos.

    It is a bag-of-hashed-tokens vector, not a semantic model. It lets the
    full RAG pipeline run without any external service.
    """

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.name = "hashing"

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = re.findall(r"[\u4e00-\u9fff]|[a-zA-Z0-9_]+", text.lower())
        if not tokens:
            return vec
        for token in tokens:
            digest = hashlib.md5(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)
