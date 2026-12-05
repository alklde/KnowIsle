from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.db.models import Workspace
from app.db.session import SessionLocal
from app.evaluation.dataset import load_dataset
from app.evaluation.generation import evaluate_generation
from app.evaluation.retrieval import evaluate_retrieval
from app.providers.registry import build_llm
from app.services.provider_service import resolve_provider_configs


def _parse_k_values(raw: str) -> tuple[int, ...]:
    values = tuple(int(part) for part in raw.split(",") if part.strip())
    if not values or any(value <= 0 for value in values):
        raise argparse.ArgumentTypeError("--ks 必须是逗号分隔的正整数，例如 1,3,5")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.runner",
        description="KnowAss 离线评测：检索命中率、MRR 与引用支撑度",
    )
    parser.add_argument("--dataset", required=True, help="JSONL 或 JSON 数组格式的评测集")
    parser.add_argument("--workspace-id", required=True, help="要评测的工作区 id")
    parser.add_argument("--top-n", type=int, default=None, help="覆盖工作区 top_n")
    parser.add_argument("--ks", type=_parse_k_values, default=(1, 3, 5), help="hit@k 的 k 列表")
    parser.add_argument("--generation", action="store_true", help="同时评测生成与引用支撑度")
    parser.add_argument(
        "--judge",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="生成评测时让模型判断引用支撑度（默认开启）",
    )
    parser.add_argument("--json", type=Path, default=None, help="把完整报告写入文件")
    parser.add_argument("--min-hit-at", type=int, default=0, help="要求 hit@k 达到该 k 才检查")
    parser.add_argument("--min-hit-rate", type=float, default=None, help="hit@k 最低通过率")
    parser.add_argument("--min-mrr", type=float, default=None, help="MRR 最低值")
    parser.add_argument(
        "--min-groundedness", type=float, default=None, help="引用支撑度最低均值"
    )
    return parser


async def _run(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    cases = load_dataset(args.dataset)
    failures: list[str] = []
    async with SessionLocal() as db:
        workspace = await db.get(Workspace, args.workspace_id)
        if workspace is None:
            raise SystemExit(f"工作区不存在: {args.workspace_id}")

        retrieval_report = await evaluate_retrieval(
            db, workspace, cases, top_n=args.top_n, k_values=args.ks
        )
        summary = retrieval_report["summary"]
        if args.min_hit_at:
            key = str(args.min_hit_at)
            if key not in summary["hit_at_k"]:
                raise SystemExit(f"--min-hit-at {key} 不在 --ks {args.ks} 中")
            if args.min_hit_rate is not None and summary["hit_at_k"][key] < args.min_hit_rate:
                failures.append(
                    f"hit@{key}={summary['hit_at_k'][key]} < {args.min_hit_rate}"
                )
        if args.min_mrr is not None and summary["mrr"] < args.min_mrr:
            failures.append(f"mrr={summary['mrr']} < {args.min_mrr}")

        report: dict[str, Any] = {"dataset": str(args.dataset), "retrieval": retrieval_report}
        if args.generation:
            configs = await resolve_provider_configs(db, workspace.id)
            llm = build_llm(configs["llm"])
            generation_report = await evaluate_generation(
                db,
                workspace,
                cases,
                llm,
                top_n=args.top_n,
                use_judge=args.judge,
            )
            report["generation"] = generation_report
            generation = generation_report["summary"]
            if (
                args.min_groundedness is not None
                and generation["groundedness"] < args.min_groundedness
            ):
                failures.append(
                    f"groundedness={generation['groundedness']} < {args.min_groundedness}"
                )
    return report, failures


def _print_summary(report: dict[str, Any]) -> None:
    retrieval = report["retrieval"]["summary"]
    ks = report["retrieval"]["k_values"]
    hits = " ".join(f"hit@{k}={retrieval['hit_at_k'][str(k)]}" for k in ks)
    print(
        f"检索：cases={retrieval['cases']} {hits} "
        f"mrr={retrieval['mrr']} "
        f"拒答通过率={retrieval['refusal_pass_rate']}"
    )
    generation = report.get("generation")
    if generation:
        summary = generation["summary"]
        print(
            f"生成：cases={summary['cases']} groundedness={summary['groundedness']} "
            f"关键词覆盖={summary['keyword_coverage']} "
            f"拒答通过率={summary['refusal_pass_rate']} errors={summary['errors']}"
        )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report, failures = asyncio.run(_run(args))
    _print_summary(report)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"完整报告已写入 {args.json}")
    if failures:
        print("未达到回归门槛：" + "；".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
