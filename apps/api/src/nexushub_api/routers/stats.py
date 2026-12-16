"""Aggregate run analytics."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import crud
from ..deps import RunWindow, SessionDep, require_api_key
from ..errors import NotFoundError
from ..services.stats import RunStats, compute_run_stats

router = APIRouter(tags=["stats"], dependencies=[Depends(require_api_key)])


@router.get("/stats", response_model=RunStats)
def run_stats(session: SessionDep, window: RunWindow, agent_id: str | None = None) -> RunStats:
    """Run volume, outcomes, token totals and latency percentiles.

    Scope with ``agent_id`` and/or a creation-time window. As in run history,
    ``since`` is inclusive and ``until`` exclusive. Offsets are converted to UTC;
    times without an offset are UTC. Latency measures finished runs only.
    """
    if agent_id is not None and crud.get_agent(session, agent_id) is None:
        raise NotFoundError(f"agent '{agent_id}' does not exist")
    since, until = window
    return compute_run_stats(session, agent_id=agent_id, since=since, until=until)
