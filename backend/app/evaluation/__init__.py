"""离线评测：检索命中、引用支撑度与回归门槛。

用法见 ``docs/evaluation.md``，命令入口::

    python -m app.evaluation.runner --dataset evaluation/datasets/example.jsonl \
        --workspace-id <workspace-id>
"""

from app.evaluation.dataset import EvalCase, load_dataset
from app.evaluation.generation import evaluate_generation
from app.evaluation.retrieval import evaluate_retrieval

__all__ = ["EvalCase", "evaluate_generation", "evaluate_retrieval", "load_dataset"]
