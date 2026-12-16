"""Run analytics: volume, outcomes, token usage and latency percentiles."""

from __future__ import annotations

import math
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlmodel import Session

from .. import crud


class RunCounts(BaseModel):
    total: int = 0
    pending: int = 0
    running: int = 0
    completed: int = 0
    failed: int = 0


class TokenTotals(BaseModel):
    prompt: int = 0
    completion: int = 0
    total: int = 0


class LatencySummary(BaseModel):
    """Wall-clock duration of finished runs, in milliseconds."""

    count: int = 0
    mean: float | None = None
    p50: float | None = None
    p95: float | None = None
    max: float | None = None


class RunStats(BaseModel):
    agent_id: str | None
    since: datetime | None
    until: datetime | None = None
    runs: RunCounts
    #: failed / (completed + failed); ``None`` when nothing has finished.
    error_rate: float | None
    tokens: TokenTotals
    latency_ms: LatencySummary


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of an ascending list (``fraction`` in (0, 1])."""
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def compute_run_stats(
    session: Session,
    *,
    agent_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> RunStats:
    by_status = crud.run_status_counts(session, agent_id=agent_id, since=since, until=until)
    counts = RunCounts(
        total=sum(by_status.values()),
        pending=by_status.get("pending", 0),
        running=by_status.get("running", 0),
        completed=by_status.get("completed", 0),
        failed=by_status.get("failed", 0),
    )
    finished = counts.completed + counts.failed
    error_rate = round(counts.failed / finished, 4) if finished else None

    tokens = TokenTotals()
    durations: list[float] = []
    for usage, started_at, finished_at in crud.finished_run_metrics(
        session, agent_id=agent_id, since=since, until=until
    ):
        if usage:
            tokens.prompt += int(usage.get("prompt_tokens", 0) or 0)
            tokens.completion += int(usage.get("completion_tokens", 0) or 0)
        if started_at is not None and finished_at is not None:
            elapsed = (_as_utc(finished_at) - _as_utc(started_at)).total_seconds() * 1000
            durations.append(max(0.0, elapsed))
    tokens.total = tokens.prompt + tokens.completion

    latency = LatencySummary(count=len(durations))
    if durations:
        durations.sort()
        latency.mean = round(sum(durations) / len(durations), 2)
        latency.p50 = round(percentile(durations, 0.50), 2)
        latency.p95 = round(percentile(durations, 0.95), 2)
        latency.max = round(durations[-1], 2)

    return RunStats(
        agent_id=agent_id,
        since=since,
        until=until,
        runs=counts,
        error_rate=error_rate,
        tokens=tokens,
        latency_ms=latency,
    )
