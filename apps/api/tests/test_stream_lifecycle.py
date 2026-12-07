"""The streamed run always reaches a terminal state."""

from __future__ import annotations

import asyncio
import contextlib

from nexusagent import ChatResult, ProviderEvent, Usage
from sqlmodel import Session

from api_fakes import FakeProvider
from nexushub_api import crud
from nexushub_api.db import engine_from_settings, init_db
from nexushub_api.deps import get_provider_factory
from nexushub_api.models import Agent as AgentRow
from nexushub_api.services import prepare_agent_run
from nexushub_api.services.streaming import DISCONNECTED_ERROR, stream_run_events


class SlowProvider(FakeProvider):
    """Streams one delta, then waits long enough for the client to vanish."""

    closed = False

    async def stream(self, messages, tools=None, **overrides):
        yield ProviderEvent(type="text_delta", delta="thinking")
        await asyncio.sleep(30)
        yield ProviderEvent(type="done", result=ChatResult(content="late", usage=Usage()))

    async def aclose(self) -> None:
        SlowProvider.closed = True


def _setup(settings):
    engine = engine_from_settings(settings)
    init_db(engine)
    session = Session(engine)
    agent = AgentRow(name="slow")
    session.add(agent)
    session.flush()
    run = crud.create_run(session, agent=agent, text_input="hi", chat_session_id=None)
    crud.mark_run_running(session, run)
    session.commit()
    return session, agent, run


def test_cancelled_stream_marks_run_failed(settings):
    """Regression: a disconnect (task cancellation) left the run 'running' forever."""
    session, agent, run = _setup(settings)
    engine_agent, prior = prepare_agent_run(
        session,
        agent_row=agent,
        chat_session=None,
        provider_factory=lambda name, **kw: SlowProvider(**kw),
    )
    SlowProvider.closed = False

    async def consume() -> list[str]:
        frames = []
        async for frame in stream_run_events(
            session,
            run=run,
            agent_row=agent,
            chat_session=None,
            engine_agent=engine_agent,
            prior=prior,
            text="hi",
        ):
            frames.append(frame)
        return frames

    async def scenario() -> None:
        task = asyncio.create_task(consume())
        await asyncio.sleep(0.2)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    session.expire_all()
    stored = crud.get_run(session, run.id)
    assert stored.status == "failed"
    assert stored.error == DISCONNECTED_ERROR
    assert stored.finished_at is not None
    assert SlowProvider.closed is True
    session.close()


def test_stream_exposes_run_id_and_persists_before_finish(fake_provider_client, headers, agent):
    with fake_provider_client.stream(
        "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        run_id = response.headers["x-run-id"]
        body = "".join(response.iter_text())
    assert "event: run_finished" in body

    run = fake_provider_client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "completed"
    assert run["output"] == "fake says hi"
    # Streamed runs now store the same full trace as synchronous runs.
    assert run["trace"]["steps"][0]["type"] == "model_call"


def test_stream_with_unusable_config_reports_failure(client, headers, agent, settings):
    with Session(engine_from_settings(settings)) as db:
        row = db.get(AgentRow, agent["id"])
        row.provider = "openai-compat"
        row.provider_config = {"timeout": "never"}
        db.add(row)
        db.commit()

    client.app.dependency_overrides.pop(get_provider_factory, None)
    with client.stream(
        "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        run_id = response.headers["x-run-id"]
        body = "".join(response.iter_text())
    assert "event: run_failed" in body
    run = client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "failed"
