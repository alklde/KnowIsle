from __future__ import annotations

import json
from pathlib import Path

from app.core.config import settings
from app.core.crypto import sha256_hex


class EmbeddingCache:
    """Small on-disk cache keyed by embedder + text hash."""

    def __init__(self, namespace: str) -> None:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in namespace)
        self.directory = settings.cache_dir / "embeddings" / safe
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, text: str) -> Path:
        return self.directory / f"{sha256_hex(text)}.json"

    def get(self, text: str) -> list[float] | None:
        path = self._path(text)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def set(self, text: str, vector: list[float]) -> None:
        path = self._path(text)
        try:
            path.write_text(json.dumps(vector), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
