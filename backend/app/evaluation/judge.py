from __future__ import annotations

import json
import re
from typing import Any

from app.providers.base import ChatMessage, LLMProvider
from app.providers.lexical import tokenize

JUDGE_SYSTEM_PROMPT = (
    "你是严格的 RAG 评测员。只判断给定资料能否支撑答案中的事实，不要补充资料之外的知识。"
)

JUDGE_USER_TEMPLATE = """问题：
{question}

资料：
{sources}

答案：
{answer}

请判断答案中的事实是否都能在资料中找到依据，并只输出如下 JSON：
{{"supported": 0.0 到 1.0 之间的数字, "reason": "不超过 80 字的理由"}}
supported = 1 表示完全有依据，0 表示大量编造或无依据。"""


def parse_judge_output(text: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", text, flags=re.S)
    if not match:
        raise ValueError("评测模型没有返回 JSON")
    data = json.loads(match.group(0))
    supported = float(data.get("supported", data.get("score", 0)))
    supported = min(1.0, max(0.0, supported))
    return {
        "supported": round(supported, 4),
        "reason": str(data.get("reason", ""))[:200],
        "judge": "llm",
    }


def heuristic_support(answer: str, sources: list[dict[str, Any]]) -> float:
    """无可用评测模型时的回退：答案词项被资料覆盖的比例。"""

    answer_terms = set(tokenize(answer))
    if not answer_terms:
        return 0.0
    source_terms: set[str] = set()
    for source in sources:
        source_terms.update(tokenize(str(source.get("text", ""))))
    if not source_terms:
        return 0.0
    supported = len(answer_terms & source_terms) / len(answer_terms)
    return round(min(1.0, supported), 4)


def _format_sources(sources: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for index, source in enumerate(sources[:6], start=1):
        text = str(source.get("text", "")).strip()[:1200]
        title = str(source.get("title", "未命名"))
        blocks.append(f"[来源 {index}] 《{title}》\n{text}")
    return "\n\n".join(blocks) or "（无资料）"


async def judge_answer(
    llm: LLMProvider,
    *,
    question: str,
    answer: str,
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """让评测模型给答案的引用支撑度打分，失败时退回词项覆盖度。"""

    messages = [
        ChatMessage(role="system", content=JUDGE_SYSTEM_PROMPT),
        ChatMessage(
            role="user",
            content=JUDGE_USER_TEMPLATE.format(
                question=question,
                sources=_format_sources(sources),
                answer=answer[:4000],
            ),
        ),
    ]
    try:
        result = await llm.chat(messages, temperature=0, max_tokens=300)
        return parse_judge_output(result.content)
    except Exception as exc:  # 评测模型不可用不应让整轮评测失败
        return {
            "supported": heuristic_support(answer, sources),
            "reason": f"评测模型不可用，使用词项覆盖度: {exc}"[:200],
            "judge": "heuristic",
        }
