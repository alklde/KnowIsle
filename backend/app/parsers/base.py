from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedDocument:
    text: str = ""
    title: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    pages: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.text.strip()
