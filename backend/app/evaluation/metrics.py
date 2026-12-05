from __future__ import annotations

from typing import Any

from app.evaluation.dataset import EvalCase
from app.providers.base import SearchHit


def _document_id(hit: SearchHit) -> str:
    return str(hit.payload.get("document_id", ""))


def _payload_text(hit: SearchHit) -> str:
    return str(hit.payload.get("text") or hit.text or "")


def keyword_coverage(text: str, keywords: list[str]) -> float | None:
    """关键词命中比例，用于没有参考答案时的粗粒度覆盖检查。"""

    if not keywords:
        return None
    lowered = text.casefold()
    matched = sum(1 for keyword in keywords if keyword.casefold() in lowered)
    return round(matched / len(keywords), 4)


def evaluate_case(
    case: EvalCase,
    hits: list[SearchHit],
    k_values: tuple[int, ...],
) -> dict[str, Any]:
    """计算单条用例的检索指标，返回可直接 JSON 序列化的字典。"""

    max_k = max(k_values)
    top_hits = hits[:max_k]
    document_ids = [_document_id(hit) for hit in top_hits]
    expected = set(case.expected_documents)

    first_rank: int | None = None
    if expected:
        for rank, document_id in enumerate(document_ids, start=1):
            if document_id in expected:
                first_rank = rank
                break

    hit_at: dict[str, bool | None] = {}
    recall_at: dict[str, float | None] = {}
    for k in k_values:
        if not expected:
            hit_at[str(k)] = None
            recall_at[str(k)] = None
            continue
        retrieved = set(document_ids[:k])
        hit_at[str(k)] = bool(retrieved & expected)
        recall_at[str(k)] = round(len(retrieved & expected) / len(expected), 4)

    keyword_text = "\n".join(_payload_text(hit) for hit in top_hits)
    coverage = keyword_coverage(keyword_text, case.expected_keywords)

    return {
        "id": case.id,
        "question": case.question,
        "should_refuse": case.should_refuse,
        "expected_documents": case.expected_documents,
        "top_document_ids": document_ids,
        "top_titles": [str(hit.payload.get("title", "")) for hit in top_hits],
        "first_relevant_rank": first_rank,
        "hit_at": hit_at,
        "recall_at": recall_at,
        "refusal_pass": (not hits) if case.should_refuse else None,
        "keyword_coverage": coverage,
    }


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _rate(flags: list[bool]) -> float:
    return round(sum(1 for flag in flags if flag) / len(flags), 4) if flags else 0.0


def aggregate(results: list[dict[str, Any]], k_values: tuple[int, ...]) -> dict[str, Any]:
    """汇总多条用例，空指标返回 0.0 并保留可用的分母。"""

    retrieval_cases = [result for result in results if result["expected_documents"]]
    refusal_cases = [result for result in results if result["should_refuse"]]
    keyword_cases = [result for result in results if result["keyword_coverage"] is not None]

    hit_rates: dict[str, float] = {}
    recall_rates: dict[str, float] = {}
    for k in k_values:
        hit_rates[str(k)] = _rate(
            [bool(result["hit_at"][str(k)]) for result in retrieval_cases]
        )
        recall_rates[str(k)] = _mean(
            [float(result["recall_at"][str(k)] or 0.0) for result in retrieval_cases]
        )

    mrr = _mean(
        [
            (1.0 / result["first_relevant_rank"])
            if result["first_relevant_rank"]
            else 0.0
            for result in retrieval_cases
        ]
    )

    return {
        "cases": len(results),
        "retrieval_cases": len(retrieval_cases),
        "refusal_cases": len(refusal_cases),
        "hit_at_k": hit_rates,
        "recall_at_k": recall_rates,
        "mrr": mrr,
        "refusal_pass_rate": _rate(
            [bool(result["refusal_pass"]) for result in refusal_cases]
        ),
        "keyword_coverage": _mean(
            [float(result["keyword_coverage"] or 0.0) for result in keyword_cases]
        ),
    }
