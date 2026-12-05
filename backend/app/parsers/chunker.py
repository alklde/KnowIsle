from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

DEFAULT_SEPARATORS = [
    "\n\n",
    "\n",
    "。",
    "！",
    "？",
    "；",
    ". ",
    "! ",
    "? ",
    "; ",
    "，",
    ", ",
    " ",
    "",
]


@dataclass
class Chunk:
    index: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _merge_pieces(pieces: list[str], chunk_size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not piece:
            continue
        if len(piece) > chunk_size:
            if current:
                chunks.append(current.strip())
                current = ""
            for start in range(0, len(piece), max(1, chunk_size - overlap)):
                chunks.append(piece[start : start + chunk_size].strip())
            continue
        if not current:
            current = piece
        elif len(current) + len(piece) + 1 <= chunk_size:
            current = f"{current}\n{piece}"
        else:
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap > 0 else ""
            current = (tail + "\n" + piece).strip() if tail else piece
    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if c]


def split_text(
    text: str,
    chunk_size: int = 1000,
    overlap: int = 150,
    separators: list[str] | None = None,
) -> list[str]:
    text = _normalize(text)
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    separators = separators or DEFAULT_SEPARATORS
    chunk_size = max(100, chunk_size)
    overlap = max(0, min(overlap, chunk_size // 2))

    for sep in separators:
        if sep and sep in text:
            pieces = text.split(sep)
            merged = _merge_pieces(pieces, chunk_size, overlap)
            if all(len(c) <= chunk_size for c in merged):
                return merged
    step = max(1, chunk_size - overlap)
    return [text[i : i + chunk_size] for i in range(0, len(text), step)]


def chunk_document(
    text: str,
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 150,
    base_metadata: dict[str, Any] | None = None,
    pages: list[str] | None = None,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    base = base_metadata or {}
    if pages:
        for page_no, page_text in enumerate(pages, start=1):
            for piece in split_text(page_text, chunk_size, chunk_overlap):
                chunks.append(
                    Chunk(
                        index=len(chunks),
                        text=piece,
                        metadata={**base, "page": page_no},
                    )
                )
    else:
        for piece in split_text(text, chunk_size, chunk_overlap):
            chunks.append(Chunk(index=len(chunks), text=piece, metadata=dict(base)))
    return chunks
