"""Failure paths: every error ends in a durable run state and one envelope."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from nexusagent import ConfigurationError, ProviderError, ProviderEvent
from sqlmodel import Session

from api_fakes import FakeProvider
from nexushub_api import crud
from nexushub_api.db import engine_from_settings
from nexushub_api.deps import get_provider_factory
from nexushub_api.main import create_app
from nexushub_api.settings import Settings


class MidStreamFailure(FakeProvider):
    """Streams a delta, then the upstream connection dies."""

    async def stream(self, messages, tools=None, **overrides):
        yield ProviderEvent(type="text_delta", delta="partial ")
        raise ProviderError("upstream reset the connection")


class Exploding(FakeProvider):
    """A provider bug: raises something that is not a NexusAgentError."""

    async def stream(self, messages, tools=None, **overrides):
        raise RuntimeError("provider bug")
        yield  # pragma: no cover - makes this an async generator


def _use(client, provider_cls):
    client.app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: provider_cls(**kwargs)
    )


def _stream(client, headers, agent_id):
    with client.stream(
        "POST", f"/v1/agents/{agent_id}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        return response.headers["x-run-id"], "".join(response.iter_text())


def test_mid_stream_provider_failure_fails_the_run(client, headers, agent):
    _use(client, MidStreamFailure)
    run_id, body = _stream(client, headers, agent["id"])
    assert "event: text_delta" in body
    assert "event: run_failed" in body
    assert run_id in body.split("event: run_failed", 1)[1]
    run = client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "failed"
    assert "upstream reset" in run["error"]


def test_unexpected_stream_error_is_recorded_without_leaking(client, headers, agent):
    _use(client, Exploding)
    run_id, body = _stream(client, headers, agent["id"])
    failure = body.split("event: run_failed", 1)[1]
    assert "internal error" in failure
    assert "provider bug" not in failure  # internals never reach the client
    run = client.get(f"/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "failed"
    assert run["error"] == "internal error: RuntimeError"


def test_unexpected_sync_error_fails_the_run_and_answers_500(settings):
    app = create_app(settings)
    app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: Exploding(**kwargs)
    )
    with TestClient(app, raise_server_exceptions=False) as http:
        key = http.post("/v1/api-keys", json={"name": "k"}).json()["key"]
        headers = {"Authorization": f"Bearer {key}"}
        agent = http.post("/v1/agents", json={"name": "a"}, headers=headers).json()
        response = http.post(
            f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers
        )
        runs = http.get("/v1/runs", headers=headers).json()["items"]
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == "internal server error"
    assert [run["status"] for run in runs] == ["failed"]  # never left "running"


def test_name_race_lost_at_commit_is_a_409(client, headers, agent, monkeypatch):
    """The unique constraint is the final word when the pre-check is raced."""
    monkeypatch.setattr(crud, "get_agent_by_name", lambda session, name: None)
    response = client.post("/v1/agents", json={"name": agent["name"]}, headers=headers)
    assert response.status_code == 409
    renamed = client.post("/v1/agents", json={"name": "other"}, headers=headers).json()
    response = client.patch(
        f"/v1/agents/{renamed['id']}", json={"name": agent["name"]}, headers=headers
    )
    assert response.status_code == 409


def test_bootstrap_race_never_mints_a_second_unauthenticated_key(client, settings, monkeypatch):
    response = client.post("/v1/api-keys", json={"name": "first"})
    assert response.status_code == 201
    real_count = crud.count_api_keys
    calls = {"n": 0}

    def racy_count(session):
        # The first check still sees an empty table (the race), later ones are real.
        calls["n"] += 1
        return 0 if calls["n"] == 1 else real_count(session)

    monkeypatch.setattr(crud, "count_api_keys", racy_count)
    response = client.post("/v1/api-keys", json={"name": "racer"})
    assert response.status_code == 401
    with Session(engine_from_settings(settings)) as db:
        assert [key.name for key in crud.list_api_keys(db)] == ["first"]


@pytest.fixture
def app_with_failing_routes(settings):
    app = create_app(settings)

    @app.get("/boom/config")
    def config_failure() -> None:
        raise ConfigurationError("provider 'x' is not configured")

    @app.get("/boom/upstream")
    def upstream_failure() -> None:
        raise ProviderError("provider returned HTTP 503")

    @app.get("/boom/bug")
    def bug() -> None:
        raise ValueError("secret internal detail")

    return app


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/boom/config", 500, "config_error"),
        ("/boom/upstream", 502, "upstream_error"),
        ("/boom/bug", 500, "internal_error"),
    ],
)
def test_global_handlers_use_the_envelope(app_with_failing_routes, path, status, code):
    with TestClient(app_with_failing_routes, raise_server_exceptions=False) as http:
        response = http.get(path)
    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert error["request_id"] == response.headers["x-request-id"]
    if code == "internal_error":
        assert "secret internal detail" not in error["message"]


def test_debug_mode_exposes_exception_text(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/d.db", debug=True, _env_file=None)
    app = create_app(settings)

    @app.get("/boom")
    def bug() -> None:
        raise ValueError("visible in debug")

    with TestClient(app, raise_server_exceptions=False) as http:
        message = http.get("/boom").json()["error"]["message"]
    assert message == "ValueError: visible in debug"
