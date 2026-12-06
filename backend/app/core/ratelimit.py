from __future__ import annotations

import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.logging import get_logger
from app.core.metrics import RATE_LIMITED
from app.db.models import User

logger = get_logger(__name__)

# KEYS[1] = sorted-set key, ARGV = now, window seconds, limit, member
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = 1
  if oldest[2] then
    retry = math.max(1, math.ceil(window - (now - tonumber(oldest[2]))))
  end
  return {0, retry}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, math.ceil(window * 1000))
return {1, 0}
"""


class SlidingWindowLimiter:
    """In-process fallback used by tests and single-replica development."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, int(window_seconds - (now - events[0])) + 1)
                return False, retry_after
            events.append(now)
            if len(self._events) > 10_000:
                self._prune(cutoff)
            return True, 0

    def _prune(self, cutoff: float) -> None:
        empty: list[str] = []
        for key, events in self._events.items():
            while events and events[0] <= cutoff:
                events.popleft()
            if not events:
                empty.append(key)
        for key in empty:
            del self._events[key]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


class RedisSlidingWindowLimiter:
    """Atomic Redis sliding window shared by every API replica."""

    def __init__(self) -> None:
        self._client = None
        self._script = None
        self._warned = False

    async def _get_client(self):
        if self._client is None:
            import redis.asyncio as redis

            self._client = redis.from_url(
                settings.redis_url, encoding="utf-8", decode_responses=True
            )
        return self._client

    async def hit(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        client = await self._get_client()
        if self._script is None:
            self._script = client.register_script(_SLIDING_WINDOW_LUA)
        now = time.time()
        allowed, retry_after = await self._script(
            keys=[f"knowass:ratelimit:{key}"],
            args=[now, window_seconds, limit, f"{now}:{uuid.uuid4().hex}"],
        )
        return bool(int(allowed)), int(retry_after)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


memory_limiter = SlidingWindowLimiter()
redis_limiter = RedisSlidingWindowLimiter()
# Backwards-compatible alias for callers/tests that reset the in-process limiter.
limiter = memory_limiter


async def hit_limit(key: str, limit: int, window_seconds: float) -> tuple[bool, int]:
    if settings.rate_limit_backend == "redis":
        try:
            return await redis_limiter.hit(key, limit, window_seconds)
        except Exception as exc:  # noqa: BLE001
            if not redis_limiter._warned:  # noqa: SLF001
                logger.warning(
                    "Redis rate limiter unavailable, falling back to per-process memory: %s",
                    exc,
                )
                redis_limiter._warned = True  # noqa: SLF001
    return memory_limiter.hit(key, limit, window_seconds)


def rate_limit(
    bucket: str, limit: Callable[[], int]
) -> Callable[..., object]:
    """Per-user rate limit; uses Redis so limits survive across replicas."""

    async def dependency(
        request: Request, user: User = Depends(get_current_user)
    ) -> None:
        if not settings.rate_limit_enabled:
            return
        allowed, retry_after = await hit_limit(
            f"{bucket}:{user.id}",
            max(1, int(limit())),
            float(settings.rate_limit_window_seconds),
        )
        if not allowed:
            RATE_LIMITED.labels(bucket=bucket).inc()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"请求过于频繁，请 {retry_after} 秒后重试",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency
