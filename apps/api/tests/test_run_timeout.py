"""NEXUS_RUN_TIMEOUT_SECONDS bounds every run."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from nexusagent import ProviderEvent

from api_fakes import FakeProvider
from nexushub_api.deps import get_provider_factory
from nexushub_api.main import create_app
from nexushub_api.settings import Settings


class Stalling(FakeProvider):
    async def stream(self, messages, tools=None, **overrides):
        yield ProviderEvent(type="text_delta", delta="hmm ")
        await asyncio.sleep(30)
        yield ProviderEvent(type="text_delta", delta="never")


@pytest.fixture
def stalled(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/t.db", run_timeout_seconds=0.3, _env_file=None
    )
    app = create_app(settings)
    app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: Stalling(**kwargs)
    )
    with TestClient(app) as http:
        key = http.post("/v1/api-keys", json={"name": "k"}).json()["key"]
        headers = {"Authorization": f"Bearer {key}"}
        agent = http.post("/v1/agents", json={"name": "a"}, headers=headers).json()
        yield http, headers, agent


def test_sync_run_over_budget_is_a_failed_run(stalled):
    http, headers, agent = stalled
    response = http.post(f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers)
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "failed"
    assert "time budget" in run["error"]


def test_streamed_run_over_budget_ends_with_run_failed(stalled):
    http, headers, agent = stalled
    with http.stream(
        "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        run_id = response.headers["x-run-id"]
        body = "".join(response.iter_text())
    assert "event: text_delta" in body
    assert "event: run_failed" in body
    run = http.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "failed"
    assert "time budget" in run["error"]


def test_zero_disables_the_budget():
    from nexushub_api.models import Agent as AgentRow
    from nexushub_api.services.runner import build_engine_agent

    agent = build_engine_agent(AgentRow(name="a"), lambda name, **kw: FakeProvider(**kw))
    assert agent.config.max_run_seconds is None
