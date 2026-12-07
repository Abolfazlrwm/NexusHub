"""provider_config validation, secret round-trips and credential scoping."""

from __future__ import annotations

from typing import ClassVar

import pytest
from sqlmodel import Session

from api_fakes import FakeProvider
from nexushub_api.db import engine_from_settings
from nexushub_api.deps import get_provider_factory
from nexushub_api.models import Agent as AgentRow
from nexushub_api.provider_config import mask_secret, restore_masked
from nexushub_api.services.runner import provider_kwargs


def stored_config(settings, agent_id):
    with Session(engine_from_settings(settings)) as db:
        return db.get(AgentRow, agent_id).provider_config


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"provider": "does-not-exist"}, "unknown provider"),
        ({"provider_config": {"timeout": "soon"}}, "timeout"),
        ({"provider_config": {"timeout": 0}}, "timeout"),
        ({"provider_config": {"timeout": 10_000}}, "timeout"),
        ({"provider_config": {"base_url": "ftp://example.com"}}, "base_url"),
        ({"provider_config": {"base_url": "not a url"}}, "base_url"),
        ({"provider_config": {"base_url": "https://u:p@example.com/v1"}}, "credentials"),
        ({"provider_config": {"api_key": 12345}}, "api_key"),
        ({"provider_config": {"default_headers": {"X": 1}}}, "default_headers"),
        ({"provider_config": {"max_retries": 99}}, "max_retries"),
        ({"provider_config": {"max_retries": "3"}}, "max_retries"),
        ({"provider_config": {"blob": "x" * 20_000}}, "limit"),
    ],
)
def test_invalid_agent_configuration_is_rejected(client, headers, payload, fragment):
    response = client.post("/v1/agents", json={"name": "bad", **payload}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert fragment in response.json()["error"]["message"]


def test_invalid_configuration_is_rejected_on_update(client, headers, agent):
    response = client.patch(
        f"/v1/agents/{agent['id']}",
        json={"provider_config": {"timeout": -1}},
        headers=headers,
    )
    assert response.status_code == 422


def test_valid_configuration_is_accepted(client, headers):
    response = client.post(
        "/v1/agents",
        json={
            "name": "ok",
            "provider": "openai",
            "provider_config": {
                "base_url": "http://localhost:11434/v1",
                "timeout": 30,
                "default_headers": {"X-Title": "nexushub"},
                "custom_option": {"kept": True},
            },
        },
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["provider_config"]["custom_option"] == {"kept": True}


def test_masked_secret_round_trip_keeps_stored_secret(client, headers, settings):
    """Regression: PATCHing back a GET response overwrote secrets with their mask."""
    created = client.post(
        "/v1/agents",
        json={
            "name": "roundtrip",
            "provider_config": {
                "api_key": "sk-original-secret-9876",
                "extra": {"token": "tok-nested-5555"},
            },
        },
        headers=headers,
    ).json()
    fetched = client.get(f"/v1/agents/{created['id']}", headers=headers).json()
    assert fetched["provider_config"]["api_key"] == "***9876"

    updated = dict(fetched["provider_config"], timeout=15)
    response = client.patch(
        f"/v1/agents/{created['id']}", json={"provider_config": updated}, headers=headers
    )
    assert response.status_code == 200

    stored = stored_config(settings, created["id"])
    assert stored["api_key"] == "sk-original-secret-9876"
    assert stored["extra"]["token"] == "tok-nested-5555"
    assert stored["timeout"] == 15


def test_secret_can_still_be_replaced(client, headers, settings):
    created = client.post(
        "/v1/agents",
        json={"name": "rotate", "provider_config": {"api_key": "sk-old-1111"}},
        headers=headers,
    ).json()
    client.patch(
        f"/v1/agents/{created['id']}",
        json={"provider_config": {"api_key": "sk-new-2222"}},
        headers=headers,
    )
    assert stored_config(settings, created["id"])["api_key"] == "sk-new-2222"


def test_restore_masked_only_matches_the_exact_mask():
    stored = {"api_key": "sk-abcdef-1234"}
    assert restore_masked({"api_key": mask_secret("sk-abcdef-1234")}, stored) == stored
    assert restore_masked({"api_key": "***9999"}, stored) == {"api_key": "***9999"}
    assert restore_masked({"api_key": "***1234"}, {}) == {"api_key": "***1234"}


class TestCredentialScoping:
    """The operator's OPENAI_API_KEY only goes to the endpoint it belongs to."""

    def test_env_key_used_for_default_endpoint(self, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
        assert provider_kwargs(AgentRow(name="a"))["api_key"] == "sk-env"

    def test_env_key_used_for_env_endpoint(self, monkeypatch):
        monkeypatch.setenv("OPENAI_BASE_URL", "http://vllm.internal:8000/v1")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
        row = AgentRow(name="a", provider_config={"base_url": "http://vllm.internal:8000/v1/"})
        kwargs = provider_kwargs(row)
        assert kwargs["api_key"] == "sk-env"

    def test_env_key_never_sent_to_agent_chosen_host(self, monkeypatch):
        """Regression: an agent could exfiltrate the env key via base_url."""
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
        row = AgentRow(name="a", provider_config={"base_url": "https://attacker.example/v1"})
        kwargs = provider_kwargs(row)
        assert kwargs["base_url"] == "https://attacker.example/v1"
        assert "api_key" not in kwargs

    def test_agent_key_wins_everywhere(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
        row = AgentRow(
            name="a",
            provider_config={"base_url": "https://other.example/v1", "api_key": "sk-agent"},
        )
        assert provider_kwargs(row)["api_key"] == "sk-agent"

    def test_max_retries_is_forwarded(self):
        row = AgentRow(name="a", provider_config={"max_retries": 0})
        assert provider_kwargs(row)["max_retries"] == 0
        assert "max_retries" not in provider_kwargs(AgentRow(name="b"))

    def test_base_url_omitted_when_not_configured(self, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        assert "base_url" not in provider_kwargs(AgentRow(name="a"))


class ClosingProvider(FakeProvider):
    instances: ClassVar[list[ClosingProvider]] = []

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.closed = False
        ClosingProvider.instances.append(self)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def closing_client(client):
    ClosingProvider.instances = []
    client.app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: ClosingProvider(**kwargs)
    )
    yield client
    client.app.dependency_overrides.pop(get_provider_factory, None)


def test_sync_run_closes_its_provider(closing_client, headers, agent):
    """Regression: every run leaked the provider's HTTP client."""
    response = closing_client.post(
        f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers
    )
    assert response.status_code == 201
    assert [p.closed for p in ClosingProvider.instances] == [True]


def test_streamed_run_closes_its_provider(closing_client, headers, agent):
    with closing_client.stream(
        "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        body = "".join(response.iter_text())
    assert "run_finished" in body
    assert [p.closed for p in ClosingProvider.instances] == [True]


def test_unusable_legacy_config_fails_the_run_cleanly(client, headers, agent, settings):
    """Rows stored before validation existed must not crash runs or leave them running."""
    with Session(engine_from_settings(settings)) as db:
        row = db.get(AgentRow, agent["id"])
        row.provider_config = {"timeout": "not-a-number"}
        db.add(row)
        db.commit()

    response = client.post(f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert "invalid provider configuration" in body["error"]
    # The raw Python error is logged server-side, never returned.
    assert "could not convert" not in body["error"]
