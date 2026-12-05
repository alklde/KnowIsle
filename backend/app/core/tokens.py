from __future__ import annotations

from functools import lru_cache


@lru_cache
def _encoder():
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # noqa: BLE001
        return None


def count_tokens(text: str) -> int:
    if not text:
        return 0
    encoder = _encoder()
    if encoder is None:
        return max(1, len(text) // 4)
    return len(encoder.encode(text))


def truncate_tokens(text: str, max_tokens: int) -> str:
    if max_tokens <= 0 or not text:
        return ""
    if count_tokens(text) <= max_tokens:
        return text
    encoder = _encoder()
    if encoder is None:
        return text[: max_tokens * 4]
    tokens = encoder.encode(text)[:max_tokens]
    return encoder.decode(tokens)
