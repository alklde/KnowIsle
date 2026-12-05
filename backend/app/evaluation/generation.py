from __future__ import annotations

import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Workspace
from app.evaluation.dataset import EvalCase
from app.evaluation.judge import judge_answer
from app.evaluation.metrics import keyword_coverage
from app.providers.base import LLMProvider, SearchHit
from app.services.chat import build_context, build_messages
from app.services.retrieval import retrieve

REFUSAL_MARKERS = (
    "无法确定",
    "无法回答",
    "没有找到",
    "资料中没有",
    "资料中未",
    "未提及",
    "不足以回答",
    "缺少相关",
)


def looks_like_refusal(answer: str) -> bool:
    return any(marker in answer for marker in REFUSAL_MARKERS)


def _sources(hits: list[SearchHit]) -> list[dict[str, Any]]:
    return [
        {"title": str(hit.payload.get("title", "未命名")), "text": hit.text}
        for hit in hits[:6]
    ]


async def evaluate_generation(
    db: AsyncSession,
    workspace: Workspace,
    cases: list[EvalCase],
    llm: LLMProvider,
    *,
    top_n: int | None = None,
    use_judge: bool = True,
) -> dict[str, Any]:
    """跑完整“检索 → 生成”，并可选地用评测模型判断引用支撑度。"""

    results: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        hits: list[SearchHit] = []
        answer = ""
        citations: list[dict[str, Any]] = []
        error: str | None = None
        groundedness: float | None = None
        judge: str | None = None
        judge_reason: str | None = None

        try:
            hits, _ = await retrieve(db, workspace, case.question, top_n=top_n)
            context, citations = build_context(hits, workspace.max_context_tokens)
            messages = build_messages(
                workspace,
                mode="query",
                context=context,
                history=[],
                question=case.question,
            )
            result = await llm.chat(messages, max_tokens=1024)
            answer = result.content.strip()
            if use_judge and hits:
                verdict = await judge_answer(
                    llm,
                    question=case.question,
                    answer=answer,
                    sources=_sources(hits),
                )
                groundedness = float(verdict["supported"])
                judge = str(verdict["judge"])
                judge_reason = str(verdict.get("reason", ""))
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        results.append(
            {
                "id": case.id,
                "question": case.question,
                "should_refuse": case.should_refuse,
                "answer": answer[:2000],
                "refusal_pass": (
                    (not hits or looks_like_refusal(answer))
                    if case.should_refuse
                    else None
                ),
                "keyword_coverage": keyword_coverage(answer, case.expected_keywords),
                "groundedness": groundedness,
                "judge": judge,
                "judge_reason": judge_reason,
                "citations": [
                    {
                        "source_id": citation.get("source_id"),
                        "document_id": citation.get("document_id"),
                        "title": citation.get("title"),
                        "page": citation.get("page"),
                    }
                    for citation in citations
                ],
                "retrieved": len(hits),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "error": error,
            }
        )

    return {
        "workspace_id": workspace.id,
        "top_n": top_n or workspace.top_n,
        "summary": _summarize(results),
        "cases": results,
    }


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _rate(flags: list[bool]) -> float:
    return round(sum(1 for flag in flags if flag) / len(flags), 4) if flags else 0.0


def _summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    judged = [result for result in results if result["groundedness"] is not None]
    refusals = [result for result in results if result["should_refuse"]]
    keyword_cases = [result for result in results if result["keyword_coverage"] is not None]
    return {
        "cases": len(results),
        "errors": sum(1 for result in results if result["error"]),
        "refusal_cases": len(refusals),
        "refusal_pass_rate": _rate(
            [bool(result["refusal_pass"]) for result in refusals]
        ),
        "keyword_coverage": _mean(
            [float(result["keyword_coverage"] or 0.0) for result in keyword_cases]
        ),
        "groundedness": _mean([float(result["groundedness"] or 0.0) for result in judged]),
        "judged_cases": len(judged),
        "avg_latency_ms": _mean([float(result["latency_ms"]) for result in results]),
    }
