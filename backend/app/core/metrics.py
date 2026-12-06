from __future__ import annotations

import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client import (
    Counter as PromCounter,
)

_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def normalize_path(path: str) -> str:
    """把 UUID/长 id 折叠成 :id，避免指标维度爆炸。"""

    parts: list[str] = []
    for part in path.split("/"):
        if _UUID.match(part) or (len(part) >= 20 and part.isalnum()):
            parts.append(":id")
        else:
            parts.append(part)
    return "/".join(parts)


REGISTRY = CollectorRegistry(auto_describe=True)
HTTP_REQUESTS = PromCounter(
    "knowass_http_requests_total",
    "HTTP requests by method, normalized path and status.",
    ["method", "path", "status"],
    registry=REGISTRY,
)
HTTP_LATENCY = Histogram(
    "knowass_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
HTTP_IN_PROGRESS = Gauge(
    "knowass_http_requests_in_progress",
    "Requests currently being served.",
    ["method"],
    registry=REGISTRY,
)
LLM_TOKENS = PromCounter(
    "knowass_llm_tokens_total",
    "Token usage by direction.",
    ["direction"],
    registry=REGISTRY,
)
RAG_HITS = Histogram(
    "knowass_rag_hits",
    "Number of retrieved chunks per query.",
    buckets=(0, 1, 2, 3, 5, 8, 12, 20, 50),
    registry=REGISTRY,
)
JOBS = PromCounter(
    "knowass_jobs_total",
    "Background jobs by type and outcome.",
    ["type", "status"],
    registry=REGISTRY,
)
RATE_LIMITED = PromCounter(
    "knowass_rate_limited_total",
    "Requests rejected by the rate limiter.",
    ["bucket"],
    registry=REGISTRY,
)


@dataclass
class RequestMetrics:
    started_at: float = field(default_factory=time.time)
    requests_total: int = 0
    errors_total: int = 0
    latency_ms_sum: float = 0.0
    by_status: Counter[str] = field(default_factory=Counter)
    by_path: Counter[str] = field(default_factory=Counter)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, method: str, path: str, status_code: int, elapsed_ms: float) -> None:
        family = f"{status_code // 100}xx"
        normalized = normalize_path(path)
        with self._lock:
            self.requests_total += 1
            self.latency_ms_sum += elapsed_ms
            self.by_status[family] += 1
            self.by_path[f"{method} {normalized}"] += 1
            if status_code >= 500:
                self.errors_total += 1
        HTTP_REQUESTS.labels(method=method, path=normalized, status=str(status_code)).inc()
        HTTP_LATENCY.labels(method=method, path=normalized).observe(elapsed_ms / 1000)

    def snapshot(self, top_paths: int = 15) -> dict[str, object]:
        with self._lock:
            uptime = max(0.0, time.time() - self.started_at)
            average = self.latency_ms_sum / self.requests_total if self.requests_total else 0.0
            return {
                "uptime_seconds": round(uptime, 1),
                "requests_total": self.requests_total,
                "errors_total": self.errors_total,
                "avg_latency_ms": round(average, 2),
                "requests_by_status": dict(sorted(self.by_status.items())),
                "top_paths": [
                    {"path": path, "count": count}
                    for path, count in self.by_path.most_common(top_paths)
                ],
            }

    def reset(self) -> None:
        with self._lock:
            self.started_at = time.time()
            self.requests_total = 0
            self.errors_total = 0
            self.latency_ms_sum = 0.0
            self.by_status.clear()
            self.by_path.clear()


metrics = RequestMetrics()


def prometheus_payload() -> bytes:
    return generate_latest(REGISTRY)


__all__ = [
    "CONTENT_TYPE_LATEST",
    "JOBS",
    "LLM_TOKENS",
    "RAG_HITS",
    "RATE_LIMITED",
    "metrics",
    "prometheus_payload",
]
