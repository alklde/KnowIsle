from __future__ import annotations

from app.providers.base import SearchHit
from app.providers.lexical import bm25_rank, reciprocal_rank_fusion, tokenize


def _hit(identifier: str, text: str, *, score: float = 0.0, chunk: int = 0) -> SearchHit:
    return SearchHit(
        id=identifier,
        score=score,
        payload={
            "document_id": identifier,
            "chunk_index": chunk,
            "text": text,
        },
    )


def test_tokenize_mixed_text() -> None:
    tokens = tokenize("KnowAss 青柠计划 4271")
    assert "knowass" in tokens
    assert "4271" in tokens
    assert "青" in tokens
    assert "青柠" in tokens
    assert "计划" in tokens


def test_bm25_prefers_exact_keyword() -> None:
    hits = [
        _hit("a", "宠物喂养指南：每天喂食两次。"),
        _hit("b", "青柠计划编号是 4271，负责人是林岚。"),
        _hit("c", "系统使用 Qdrant 做向量检索。"),
    ]
    ranked = bm25_rank("青柠计划编号 4271", hits, top_k=2)
    assert ranked
    assert ranked[0].id == "b"
    assert ranked[0].score > 0


def test_reciprocal_rank_fusion_merges_sources() -> None:
    dense = [_hit("a", "alpha", score=0.8), _hit("b", "beta", score=0.5)]
    lexical = [_hit("b", "beta", score=3.0), _hit("c", "gamma", score=1.0)]
    fused = reciprocal_rank_fusion(dense, lexical, limit=10)
    assert [hit.id for hit in fused] == ["b", "a", "c"]
    by_id = {hit.id: hit for hit in fused}
    assert by_id["b"].payload["dense_score"] == 0.5
    assert by_id["b"].payload["keyword_score"] == 3.0
    assert by_id["a"].payload["rrf_score"] > 0
    assert "dense_score" not in by_id["c"].payload


def test_weighted_rrf_can_favour_keyword_or_dense() -> None:
    dense = [_hit("dense-top", "alpha", score=0.9), _hit("shared", "beta", score=0.4)]
    lexical = [_hit("keyword-top", "gamma", score=6.0), _hit("shared", "beta", score=2.0)]

    keyword_heavy = reciprocal_rank_fusion(
        dense, lexical, limit=10, dense_weight=0.0, keyword_weight=1.0
    )
    assert keyword_heavy[0].id == "keyword-top"

    dense_heavy = reciprocal_rank_fusion(
        dense, lexical, limit=10, dense_weight=1.0, keyword_weight=0.0
    )
    assert dense_heavy[0].id == "dense-top"
