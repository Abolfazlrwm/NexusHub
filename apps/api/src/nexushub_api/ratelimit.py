"""Per-API-key request rate limiting (token bucket, in process).

Two budgets protect a deployment from a leaked key or a runaway client:

- ``NEXUS_RATE_LIMIT_PER_MINUTE`` applies to every authenticated request;
- ``NEXUS_RUN_RATE_LIMIT_PER_MINUTE`` additionally applies to run
  creation, which is where provider tokens (and money) are spent.

Each budget is a token bucket: it allows bursts up to the per-minute
limit and refills continuously. A value of ``0`` disables that budget.

State lives in process memory, so each worker process enforces its own
budget; with N uvicorn workers the effective ceiling is N times the
setting. Use a reverse proxy or gateway for a cluster-wide limit.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    """Thread-safe token buckets keyed by an arbitrary string."""

    def __init__(
        self,
        per_minute: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.per_minute = per_minute
        self._rate = per_minute / 60.0
        self._clock = clock
        self._max_keys = max_keys
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.per_minute > 0

    def acquire(self, key: str) -> float | None:
        """Take one token for ``key``.

        Returns ``None`` when allowed, otherwise the seconds until a token
        becomes available (suitable for a ``Retry-After`` header).
        """
        if not self.enabled:
            return None
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                if len(self._buckets) >= self._max_keys:
                    self._evict_full(now)
                bucket = _Bucket(tokens=float(self.per_minute), updated=now)
                self._buckets[key] = bucket
            else:
                elapsed = max(0.0, now - bucket.updated)
                bucket.tokens = min(float(self.per_minute), bucket.tokens + elapsed * self._rate)
                bucket.updated = now
            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return None
            return (1.0 - bucket.tokens) / self._rate

    def _evict_full(self, now: float) -> None:
        """Drop buckets that have refilled completely (they carry no state)."""
        refill_seconds = 60.0
        stale = [k for k, b in self._buckets.items() if now - b.updated >= refill_seconds]
        for key in stale:
            del self._buckets[key]
        if len(self._buckets) >= self._max_keys:
            # Still full: drop the least recently used half.
            ordered = sorted(self._buckets.items(), key=lambda item: item[1].updated)
            for key, _ in ordered[: len(ordered) // 2]:
                del self._buckets[key]


def retry_after_header(seconds: float) -> str:
    """Whole seconds, rounded up, never below 1."""
    return str(max(1, math.ceil(seconds)))
