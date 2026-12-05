from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class CollectorError(ValueError):
    """Raised when a collector cannot fetch or parse a remote resource."""


@dataclass(slots=True)
class CollectedDocument:
    title: str
    text: str
    source_type: str
    source_uri: str
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
