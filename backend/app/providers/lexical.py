from __future__ import annotations

import math
import re
from collections import Counter

from app.providers.base import SearchHit

_WORD_RE = re.compile(r"[a-z0-9_]+")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")


def tokenize(text: str) -> list[str]:
    lowered = text.lower()
    tokens = _WORD_RE.findall(lowered)
    for run in _CJK_RE.findall(lowered):
        tokens.extend(run)
        tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    return tokens


def bm25_rank(query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
    query_terms = Counter(tokenize(query))
    if not query_terms or not hits:
        return []

    documents = [tokenize(hit.text) for hit in hits]
    total = len(documents)
    average_length = sum(len(tokens) for tokens in documents) / total or 1.0
    document_frequency: Counter[str] = Counter()
    for tokens in documents:
        document_frequency.update(set(tokens))

    idf = {
        term: math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
        for term in query_terms
    }

    scored: list[SearchHit] = []
    for hit, tokens in zip(hits, documents, strict=False):
        frequencies = Counter(tokens)
        length = len(tokens)
        score = 0.0
        for term, query_frequency in query_terms.items():
            frequency = frequencies.get(term, 0)
            if not frequency:
                continue
            denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * length / average_length)
            score += query_frequency * idf[term] * frequency * 2.5 / denominator
        if score > 0:
            scored.append(
                SearchHit(id=hit.id, score=score, payload=dict(hit.payload))
            )

    scored.sort(key=lambda item: item.score, reverse=True)
    return scored[:top_k]


def _hit_key(hit: SearchHit) -> str:
    document_id = hit.payload.get("document_id")
    if document_id is None:
        return hit.id
    return f"{document_id}:{hit.payload.get('chunk_index', 0)}"


def reciprocal_rank_fusion(
    dense_hits: list[SearchHit],
    lexical_hits: list[SearchHit],
    *,
    limit: int,
    rank_constant: int = 60,
    dense_weight: float = 1.0,
    keyword_weight: float = 1.0,
) -> list[SearchHit]:
    """加权 RRF：权重只缩放每一路的贡献，不要求两路分数量纲一致。"""

    fused: dict[str, dict[str, object]] = {}
    weights = {"dense": dense_weight, "lexical": keyword_weight}
    for source, hits in (("dense", dense_hits), ("lexical", lexical_hits)):
        weight = weights[source]
        for rank, hit in enumerate(hits, start=1):
            key = _hit_key(hit)
            entry = fused.setdefault(
                key,
                {"hit": hit, "rrf": 0.0, "dense": None, "lexical": None},
            )
            entry["rrf"] = float(entry["rrf"]) + weight / (rank_constant + rank)
            entry[source] = hit.score

    results: list[SearchHit] = []
    for entry in fused.values():
        hit = entry["hit"]
        dense_score = entry["dense"]
        lexical_score = entry["lexical"]
        payload = dict(hit.payload)
        payload["rrf_score"] = round(float(entry["rrf"]), 6)
        if dense_score is not None:
            payload["dense_score"] = round(float(dense_score), 6)
        if lexical_score is not None:
            payload["keyword_score"] = round(float(lexical_score), 6)
        lexical_normalized = (
            1 - math.exp(-float(lexical_score) / 5) if lexical_score is not None else 0.0
        )
        score = max(float(dense_score or 0.0), lexical_normalized)
        results.append(SearchHit(id=hit.id, score=score, payload=payload))

    results.sort(key=lambda item: float(item.payload["rrf_score"]), reverse=True)
    return results[:limit]
