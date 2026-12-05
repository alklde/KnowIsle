from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class EvalCase:
    """一条评测用例。

    ``expected_documents`` 使用数据库中的 document id；一条问题可以对应多篇文档。
    只做检索评测时 ``reference_answer`` 可以省略。
    """

    id: str
    question: str
    expected_documents: list[str] = field(default_factory=list)
    expected_keywords: list[str] = field(default_factory=list)
    should_refuse: bool = False
    reference_answer: str | None = None
    mode: str = "query"
    notes: str | None = None


def _as_str_list(value: Any, field_name: str, case_id: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"用例 {case_id}: {field_name} 必须是字符串数组")
    return [item.strip() for item in value if item.strip()]


def _parse_case(raw: Any, index: int) -> EvalCase:
    if not isinstance(raw, dict):
        raise ValueError(f"第 {index + 1} 条用例必须是 JSON 对象")
    case_id = str(raw.get("id") or f"case-{index + 1}").strip()
    question = str(raw.get("question") or "").strip()
    if not question:
        raise ValueError(f"用例 {case_id}: question 不能为空")
    expected = raw.get("expected_documents", raw.get("expected_document_ids"))
    keywords = raw.get("expected_keywords", raw.get("keywords"))
    return EvalCase(
        id=case_id,
        question=question,
        expected_documents=_as_str_list(expected, "expected_documents", case_id),
        expected_keywords=_as_str_list(keywords, "expected_keywords", case_id),
        should_refuse=bool(raw.get("should_refuse", False)),
        reference_answer=raw.get("reference_answer") or None,
        mode=str(raw.get("mode") or "query"),
        notes=raw.get("notes") or None,
    )


def load_dataset(path: str | Path) -> list[EvalCase]:
    """读取 JSONL（或 JSON 数组）格式的评测集，空行与 ``#`` 注释会被忽略。"""

    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    if not stripped:
        raise ValueError(f"评测集为空: {path}")

    if stripped.startswith("["):
        raw_cases = json.loads(stripped)
        if not isinstance(raw_cases, list):
            raise ValueError("评测集 JSON 必须是数组")
    else:
        raw_cases = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                raw_cases.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"第 {line_no} 行不是合法 JSON: {exc}") from exc

    if not raw_cases:
        raise ValueError(f"评测集没有用例: {path}")

    cases = [_parse_case(raw, index) for index, raw in enumerate(raw_cases)]
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError(f"用例 id 重复: {case.id}")
        seen.add(case.id)
    return cases
