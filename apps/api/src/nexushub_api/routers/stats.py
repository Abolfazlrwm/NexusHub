"""Aggregate run analytics."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends

from .. import crud
from ..deps import SessionDep, require_api_key
from ..errors import NotFoundError
from ..services.stats import RunStats, compute_run_stats

router = APIRouter(tags=["stats"], dependencies=[Depends(require_api_key)])


@router.get("/stats", response_model=RunStats)
def run_stats(
    session: SessionDep, agent_id: str | None = None, since: datetime | None = None
) -> RunStats:
    """Run volume, outcomes, token totals and latency percentiles.

    Scope with ``agent_id`` and/or ``since`` (ISO-8601, compared against
    run creation time). Latency is the wall-clock duration of finished runs.
    """
    if agent_id is not None and crud.get_agent(session, agent_id) is None:
        raise NotFoundError(f"agent '{agent_id}' does not exist")
    return compute_run_stats(session, agent_id=agent_id, since=since)
