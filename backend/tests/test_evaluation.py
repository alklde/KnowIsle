from __future__ import annotations

import json

import httpx
import pytest
from app.db.models import Workspace
from app.db.session import SessionLocal
from app.evaluation.dataset import EvalCase, load_dataset
from app.evaluation.generation import evaluate_generation
from app.evaluation.metrics import aggregate, evaluate_case
from app.evaluation.retrieval import evaluate_retrieval
from app.providers.base import ChatResult, SearchHit

from tests.conftest import auth, register


def _hit(document_id: str, text: str = "", title: str = "文档") -> SearchHit:
    return SearchHit(
        id=f"{document_id}-0",
        score=0.5,
        payload={
            "document_id": document_id,
            "chunk_index": 0,
            "text": text,
            "title": title,
        },
    )


def test_metrics_hit_mrr_refusal_and_keywords():
    case_one = EvalCase(
        id="c1",
        question="退款期限？",
        expected_documents=["doc-b"],
        expected_keywords=["七天"],
    )
    case_two = EvalCase(id="c2", question="发票？", expected_documents=["doc-c"])
    case_three = EvalCase(id="c3", question="无关问题", should_refuse=True)

    row_one = evaluate_case(
        case_one, [_hit("doc-a"), _hit("doc-b", "购买后七天内可退款")], (1, 3)
    )
    row_two = evaluate_case(case_two, [_hit("doc-c")], (1, 3))
    row_three = evaluate_case(case_three, [], (1, 3))

    assert row_one["first_relevant_rank"] == 2
    assert row_one["hit_at"] == {"1": False, "3": True}
    assert row_one["keyword_coverage"] == 1.0
    assert row_three["refusal_pass"] is True

    summary = aggregate([row_one, row_two, row_three], (1, 3))
    assert summary["retrieval_cases"] == 2
    assert summary["hit_at_k"]["1"] == 0.5
    assert summary["hit_at_k"]["3"] == 1.0
    assert summary["mrr"] == 0.75
    assert summary["refusal_pass_rate"] == 1.0


def test_load_dataset_jsonl_and_json_array(tmp_path):
    jsonl = tmp_path / "cases.jsonl"
    jsonl.write_text(
        "\n".join(
            [
                "# 注释与空行会被忽略",
                "",
                json.dumps(
                    {"id": "a", "question": "问题一", "expected_documents": ["d1"]},
                    ensure_ascii=False,
                ),
                json.dumps(
                    {
                        "id": "b",
                        "question": "问题二",
                        "expected_document_ids": ["d2"],
                        "expected_keywords": ["关键词"],
                        "should_refuse": True,
                    },
                    ensure_ascii=False,
                ),
            ]
        ),
        encoding="utf-8",
    )
    cases = load_dataset(jsonl)
    assert [case.id for case in cases] == ["a", "b"]
    assert cases[1].expected_documents == ["d2"]
    assert cases[1].should_refuse is True

    array = tmp_path / "cases.json"
    array.write_text(
        json.dumps([{"id": "x", "question": "问题"}], ensure_ascii=False),
        encoding="utf-8",
    )
    assert load_dataset(array)[0].question == "问题"

    duplicate = tmp_path / "duplicate.jsonl"
    duplicate.write_text(
        "\n".join(
            [
                json.dumps({"id": "same", "question": "一"}),
                json.dumps({"id": "same", "question": "二"}),
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="重复"):
        load_dataset(duplicate)


async def _seed_policy(client: httpx.AsyncClient) -> tuple[str, str]:
    token = await register(client, "evaluser")
    headers = auth(token)
    workspace = await client.post(
        "/api/v1/workspaces", json={"name": "评测工作区"}, headers=headers
    )
    assert workspace.status_code == 201, workspace.text
    workspace_id = workspace.json()["id"]
    updated = await client.patch(
        f"/api/v1/workspaces/{workspace_id}",
        json={
            "similarity_threshold": 0.0,
            "hybrid_enabled": False,
            "chunk_size": 300,
            "chunk_overlap": 30,
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text

    upload = await client.post(
        "/api/v1/documents/upload",
        files={
            "file": (
                "policy.txt",
                "退款政策：购买后七天内可申请退款，逾期不受理。发票请在订单页申请。".encode(),
                "text/plain",
            )
        },
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    embedded = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        json={"document_id": document_id, "async_mode": False},
        headers=headers,
    )
    assert embedded.status_code == 202, embedded.text
    assert embedded.json()["status"] == "embedded"
    return workspace_id, document_id


async def test_evaluate_retrieval_against_workspace(client: httpx.AsyncClient):
    workspace_id, document_id = await _seed_policy(client)
    cases = [
        EvalCase(id="q1", question="退款期限是多久？", expected_documents=[document_id]),
        EvalCase(
            id="q2",
            question="退款怎么申请？",
            expected_documents=[document_id],
            expected_keywords=["七天"],
        ),
    ]

    async with SessionLocal() as db:
        workspace = await db.get(Workspace, workspace_id)
        assert workspace is not None
        report = await evaluate_retrieval(db, workspace, cases, top_n=3)

    summary = report["summary"]
    assert summary["retrieval_cases"] == 2
    assert summary["hit_at_k"]["1"] == 1.0
    assert summary["mrr"] == 1.0
    assert report["cases"][1]["keyword_coverage"] == 1.0


class _AnswerLLM:
    model = "eval-fake"

    async def chat(self, messages, **kwargs):
        del messages, kwargs
        return ChatResult(content="退款需在购买后七天内申请，逾期不受理。[来源 1]")


async def test_evaluate_generation_without_judge(client: httpx.AsyncClient):
    workspace_id, document_id = await _seed_policy(client)
    cases = [
        EvalCase(
            id="g1",
            question="退款期限是多久？",
            expected_documents=[document_id],
            expected_keywords=["七天"],
        )
    ]

    async with SessionLocal() as db:
        workspace = await db.get(Workspace, workspace_id)
        assert workspace is not None
        report = await evaluate_generation(
            db, workspace, cases, _AnswerLLM(), use_judge=False
        )

    summary = report["summary"]
    assert summary["errors"] == 0
    assert summary["keyword_coverage"] == 1.0
    assert summary["groundedness"] == 0.0
    assert summary["judged_cases"] == 0
    assert report["cases"][0]["citations"]


async def test_runner_thresholds(client: httpx.AsyncClient, tmp_path):
    from app.evaluation import runner

    workspace_id, document_id = await _seed_policy(client)
    dataset = tmp_path / "runner.jsonl"
    dataset.write_text(
        json.dumps(
            {
                "id": "r1",
                "question": "退款期限是多久？",
                "expected_documents": [document_id],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    args = runner.build_parser().parse_args(
        [
            "--dataset",
            str(dataset),
            "--workspace-id",
            workspace_id,
            "--ks",
            "1,3",
            "--min-hit-at",
            "1",
            "--min-hit-rate",
            "1.0",
            "--min-mrr",
            "1.0",
        ]
    )
    report, failures = await runner._run(args)
    assert failures == []
    assert report["retrieval"]["summary"]["hit_at_k"]["1"] == 1.0
