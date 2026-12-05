from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Workspace
from app.evaluation.dataset import EvalCase
from app.evaluation.metrics import aggregate, evaluate_case
from app.providers.base import SearchHit
from app.services.retrieval import retrieve


async def evaluate_retrieval(
    db: AsyncSession,
    workspace: Workspace,
    cases: list[EvalCase],
    *,
    top_n: int | None = None,
    k_values: tuple[int, ...] = (1, 3, 5),
) -> dict[str, Any]:
    """对评测集逐条跑检索，返回逐条明细与汇总指标。"""

    k_values = tuple(sorted({int(k) for k in k_values if int(k) > 0}))
    if not k_values:
        raise ValueError("k_values 至少需要一个正整数")

    results: list[dict[str, Any]] = []
    for case in cases:
        hits: list[SearchHit] = []
        error: str | None = None
        try:
            hits, _ = await retrieve(db, workspace, case.question, top_n=top_n)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        row = evaluate_case(case, hits, k_values)
        row["retrieved"] = len(hits)
        row["error"] = error
        results.append(row)

    return {
        "workspace_id": workspace.id,
        "top_n": top_n or workspace.top_n,
        "k_values": list(k_values),
        "summary": aggregate(results, k_values),
        "cases": results,
    }
