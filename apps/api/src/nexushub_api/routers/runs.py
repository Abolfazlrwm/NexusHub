"""Run endpoints: execute agents and stream them over SSE.

Both endpoints follow the same contract: the request succeeds (201) once
the agent and session exist, and the *outcome* is recorded on the run
resource. A provider outage therefore lands as a run with
``status="failed"`` and an ``error`` message rather than a 5xx — clients
can always poll for a durable answer instead of retrying blind.
"""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from nexusagent import NexusAgentError

from .. import crud
from ..deps import (
    PageParams,
    ProviderFactoryDep,
    RunWindow,
    SessionDep,
    charge_run_budget,
    require_api_key,
)
from ..errors import NotFoundError
from ..models import Agent, ChatSession, Run
from ..pagination import Page
from ..schemas import RunCreate, RunRead
from ..services import execute_run, persist_new_messages, prepare_agent_run, seed_memory
from ..services.streaming import sse, stream_headers, stream_run_events

router = APIRouter(tags=["runs"], dependencies=[Depends(require_api_key)])


def _get_agent_or_404(session: SessionDep, agent_id: str) -> Agent:
    agent = crud.get_agent(session, agent_id)
    if agent is None:
        raise NotFoundError(f"agent '{agent_id}' does not exist")
    return agent


def _run_budget(request: Request) -> float | None:
    seconds = request.app.state.settings.run_timeout_seconds
    return float(seconds) if seconds else None


def _record_run(request: Request, run: Run, mode: str) -> None:
    metrics = getattr(request.app.state, "metrics", None)
    if metrics is not None:
        metrics.record_run(run, mode)


def _resolve_session(
    session: SessionDep, agent: Agent, session_id: str | None
) -> ChatSession | None:
    if session_id is None:
        return None
    chat_session = crud.get_session_by_id(session, session_id)
    if chat_session is None or chat_session.agent_id != agent.id:
        raise NotFoundError(f"session '{session_id}' does not exist for this agent")
    return chat_session


@router.post(
    "/agents/{agent_id}/runs",
    status_code=status.HTTP_201_CREATED,
    response_model=RunRead,
    dependencies=[Depends(charge_run_budget)],
    responses={429: {"description": "Per-key run rate limit exceeded"}},
)
async def create_run(
    agent_id: str,
    data: RunCreate,
    request: Request,
    session: SessionDep,
    factory: ProviderFactoryDep,
) -> Run:
    agent = _get_agent_or_404(session, agent_id)
    chat_session = _resolve_session(session, agent, data.session_id)
    chat_session_id = chat_session.id if chat_session else None
    run = crud.create_run(
        session, agent=agent, text_input=data.input, chat_session_id=chat_session_id
    )
    crud.mark_run_running(session, run)
    # The run row is durable before the engine call starts: a provider that
    # hangs for minutes must not hold the write lock, and concurrent
    # requests (last_used_at touches included) must not see a stale state.
    session.commit()
    session.refresh(run)
    try:
        result, prior = await execute_run(
            session,
            agent_row=agent,
            text=data.input,
            chat_session=chat_session,
            provider_factory=factory,
            max_run_seconds=_run_budget(request),
        )
    except NexusAgentError as exc:
        crud.mark_run_finished(session, run, error=str(exc))
        session.commit()
        session.refresh(run)
        _record_run(request, run, "sync")
        return run
    except Exception as exc:
        # Never leave a run stuck in "running": record the failure, then
        # let the error envelope answer 500.
        session.rollback()
        crud.mark_run_finished(session, run, error=f"internal error: {type(exc).__name__}")
        session.commit()
        _record_run(request, run, "sync")
        raise

    if chat_session is not None:
        persist_new_messages(
            session,
            chat_session.id,
            full=result.messages,
            prior=prior,
            has_system_prompt=bool(agent.system_prompt),
        )
    crud.mark_run_finished(
        session,
        run,
        output=result.output,
        iterations=result.iterations,
        finish_reason=result.finish_reason.value,
        usage=result.usage.model_dump(),
        trace=result.trace.model_dump(),
    )
    session.commit()
    session.refresh(run)
    _record_run(request, run, "sync")
    return run


@router.post(
    "/agents/{agent_id}/runs/stream",
    response_class=StreamingResponse,
    dependencies=[Depends(charge_run_budget)],
    responses={
        200: {"content": {"text/event-stream": {}}},
        429: {"description": "Per-key run rate limit exceeded"},
    },
)
async def stream_run(
    agent_id: str,
    data: RunCreate,
    request: Request,
    session: SessionDep,
    factory: ProviderFactoryDep,
) -> StreamingResponse:
    """Execute a run and stream engine events over SSE.

    The stored run's id is returned in the ``X-Run-Id`` response header, so
    clients can fetch the durable record after (or while) streaming.
    """
    agent = _get_agent_or_404(session, agent_id)
    chat_session = _resolve_session(session, agent, data.session_id)
    chat_session_id = chat_session.id if chat_session else None
    run = crud.create_run(
        session, agent=agent, text_input=data.input, chat_session_id=chat_session_id
    )
    crud.mark_run_running(session, run)
    session.commit()
    session.refresh(run)

    try:
        engine_agent, prior = prepare_agent_run(
            session,
            agent_row=agent,
            chat_session=chat_session,
            provider_factory=factory,
            max_run_seconds=_run_budget(request),
        )
        await seed_memory(engine_agent, prior)
    except NexusAgentError as exc:
        # Configuration problems surface as a failed run, like the sync path.
        crud.mark_run_finished(session, run, error=str(exc))
        session.commit()
        _record_run(request, run, "stream")
        failure = sse("run_failed", json.dumps({"run_id": run.id, "error": str(exc)}))
        return StreamingResponse(
            iter([failure]), media_type="text/event-stream", headers=stream_headers(run)
        )

    return StreamingResponse(
        stream_run_events(
            session,
            run=run,
            agent_row=agent,
            chat_session=chat_session,
            engine_agent=engine_agent,
            prior=prior,
            text=data.input,
            on_finished=lambda finished: _record_run(request, finished, "stream"),
        ),
        media_type="text/event-stream",
        headers=stream_headers(run),
    )


@router.get("/runs", response_model=Page[RunRead])
def list_runs(
    params: PageParams,
    window: RunWindow,
    session: SessionDep,
    agent_id: str | None = None,
    status: Literal["pending", "running", "completed", "failed"] | None = None,
    session_id: str | None = None,
    order: Literal["asc", "desc"] = "asc",
) -> Page[RunRead]:
    """Run history, filterable by agent, status and session.

    Filter by creation time: ``since`` is inclusive and ``until`` exclusive.
    Offsets are converted to UTC; times without an offset are UTC.
    ``order=desc`` returns the newest runs first (the usual view for a
    history page); the default stays oldest-first for compatibility.
    """
    limit, offset = params
    since, until = window
    runs, total = crud.list_runs(
        session,
        agent_id,
        limit,
        offset,
        status=status,
        chat_session_id=session_id,
        newest_first=order == "desc",
        since=since,
        until=until,
    )
    return Page(
        items=[RunRead.model_validate(run) for run in runs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(run_id: str, session: SessionDep) -> Run:
    run = crud.get_run(session, run_id)
    if run is None:
        raise NotFoundError(f"run '{run_id}' does not exist")
    return run
