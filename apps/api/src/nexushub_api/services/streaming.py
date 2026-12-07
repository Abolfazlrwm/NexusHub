"""Server-sent-event execution of a run.

The engine's event protocol is forwarded verbatim. Around it this module
guarantees that the stored run always reaches a terminal state:

- ``run_finished`` is persisted (transcript, usage, full trace) *before*
  the event is sent, so a client that fetches the run right after seeing
  the event never observes a stale ``running`` row;
- upstream failures become a ``failed`` run plus a ``run_failed`` event;
- a client that disconnects (task cancellation, or the generator being
  closed) leaves a ``failed`` run behind instead of an orphaned
  ``running`` one;
- the provider's HTTP client is always released, shielded from the
  cancellation that ends the request.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

import anyio
from nexusagent import Agent, NexusAgentError
from nexusagent import Message as EngineMessage
from sqlmodel import Session

from .. import crud
from ..models import Agent as AgentRow
from ..models import ChatSession, Run
from .runner import close_provider, persist_new_messages

logger = logging.getLogger(__name__)

DISCONNECTED_ERROR = "client disconnected before completion"


def sse(event: str, data: str) -> str:
    """Format one server-sent event."""
    return f"event: {event}\ndata: {data}\n\n"


def _fail(session: Session, run: Run, error: str) -> None:
    """Mark ``run`` failed, tolerating a session left dirty by the failure."""
    try:
        session.rollback()
        crud.mark_run_finished(session, run, error=error)
        session.commit()
    except Exception:  # pragma: no cover - the database itself is gone
        logger.exception("could not record failure of run %s", run.id)


async def stream_run_events(
    session: Session,
    *,
    run: Run,
    agent_row: AgentRow,
    chat_session: ChatSession | None,
    engine_agent: Agent,
    prior: list[EngineMessage],
    text: str,
    on_finished: Callable[[Run], None] | None = None,
) -> AsyncIterator[str]:
    """Execute ``engine_agent`` and yield SSE frames, recording the outcome.

    ``on_finished`` is called once with the run row after it reached its
    terminal state (used for metrics); its failures never affect the stream.
    """
    terminal = False
    try:
        async for event in engine_agent.run_stream(text):
            if event.type == "run_finished":
                if chat_session is not None:
                    persist_new_messages(
                        session,
                        chat_session.id,
                        full=await engine_agent.memory.messages(),
                        prior=prior,
                        has_system_prompt=bool(agent_row.system_prompt),
                    )
                crud.mark_run_finished(
                    session,
                    run,
                    output=event.output,
                    iterations=event.iterations,
                    finish_reason=event.finish_reason.value,
                    usage=event.usage.model_dump(),
                    trace=event.trace.model_dump(),
                )
                session.commit()
                terminal = True
            yield sse(event.type, event.model_dump_json())

        if not terminal:
            terminal = True
            _fail(session, run, "stream ended without a run_finished event")
            yield sse("run_failed", json.dumps({"run_id": run.id, "error": "incomplete stream"}))
    except NexusAgentError as exc:
        terminal = True
        _fail(session, run, str(exc))
        yield sse("run_failed", json.dumps({"run_id": run.id, "error": str(exc)}))
    except (asyncio.CancelledError, GeneratorExit):
        if not terminal:
            terminal = True
            _fail(session, run, DISCONNECTED_ERROR)
        raise
    except Exception as exc:
        terminal = True
        logger.exception("streamed run %s failed", run.id)
        _fail(session, run, f"internal error: {type(exc).__name__}")
        yield sse("run_failed", json.dumps({"run_id": run.id, "error": "internal error"}))
    finally:
        with anyio.CancelScope(shield=True):
            await close_provider(engine_agent)
        if terminal and on_finished is not None:
            try:
                on_finished(run)
            except Exception:  # pragma: no cover - observability must not break runs
                logger.exception("run finish hook failed for %s", run.id)


def stream_headers(run: Run) -> dict[str, Any]:
    """Response headers for a run stream; ``X-Run-Id`` names the stored run."""
    return {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Run-Id": run.id}
