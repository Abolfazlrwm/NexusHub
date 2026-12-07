"""Shared fixtures for the API test suite."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from nexusagent import ChatResult, ProviderEvent, Usage
from nexusagent.providers.base import ChatProvider

from nexushub_api.deps import get_provider_factory
from nexushub_api.main import create_app
from nexushub_api.settings import Settings


class FakeProvider(ChatProvider):
    """Deterministic provider for tests: echoes a fixed answer."""

    name = "fake"

    def __init__(self, *, model: str = "fake-mini", **kwargs: object) -> None:
        self.model = model

    async def complete(self, messages, tools=None, **overrides):
        return ChatResult(
            content="fake says hi",
            usage=Usage(prompt_tokens=2, completion_tokens=3),
            model=self.model,
        )

    async def stream(self, messages, tools=None, **overrides):
        yield ProviderEvent(type="text_delta", delta="fake ")
        yield ProviderEvent(type="text_delta", delta="says hi")
        yield ProviderEvent(
            type="done",
            result=ChatResult(
                content="fake says hi",
                usage=Usage(prompt_tokens=2, completion_tokens=3),
                model=self.model,
            ),
        )


def _reset_database(url: str) -> None:
    """Drop every table (and the migration stamp) in a shared test database."""
    from sqlalchemy import text
    from sqlmodel import SQLModel

    from nexushub_api.db import get_engine

    engine = get_engine(url)
    with engine.begin() as connection:
        SQLModel.metadata.drop_all(connection)
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))


@pytest.fixture(autouse=True)
def _dispose_engines():
    """Close every engine a test created (CLI and direct-session tests too)."""
    yield
    from nexushub_api import db

    for url in list(db._engines):
        db.dispose_engine(url)


@pytest.fixture
def settings(tmp_path):
    """Per-test settings; SQLite by default.

    Set NEXUS_TEST_DATABASE_URL (e.g. a CI Postgres service) to run the
    suite against another backend; the database is wiped around each test.
    """
    url = os.getenv("NEXUS_TEST_DATABASE_URL")
    if not url:
        yield Settings(database_url=f"sqlite:///{tmp_path}/test.db", _env_file=None)
        return
    _reset_database(url)
    yield Settings(database_url=url, _env_file=None)
    _reset_database(url)


@pytest.fixture
def client(settings):
    app = create_app(settings)
    with TestClient(app) as http:
        yield http


@pytest.fixture
def fake_provider_client(client):
    """Client whose runs execute against FakeProvider instead of HTTP."""

    def factory(name: str, **kwargs):
        return FakeProvider(**kwargs)

    client.app.dependency_overrides[get_provider_factory] = lambda: factory
    yield client
    client.app.dependency_overrides.pop(get_provider_factory, None)


@pytest.fixture
def headers(client):
    """Authenticate via the bootstrap rule (no active keys yet)."""
    response = client.post("/v1/api-keys", json={"name": "tests"})
    assert response.status_code == 201
    key = response.json()["key"]
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def agent(client, headers):
    """One created agent, ready for sessions and runs."""
    response = client.post(
        "/v1/agents",
        json={"name": "helper", "system_prompt": "You are helpful."},
        headers=headers,
    )
    assert response.status_code == 201
    return response.json()
