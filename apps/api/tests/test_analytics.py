"""Catalog discovery, run-history filters and run statistics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from nexushub_api import crud
from nexushub_api.db import engine_from_settings
from nexushub_api.models import Agent as AgentRow
from nexushub_api.services.stats import percentile

# -- catalog ---------------------------------------------------------------------------


def test_tools_catalog(client, headers):
    tools = client.get("/v1/tools", headers=headers).json()
    names = [tool["name"] for tool in tools]
    assert names == sorted(names)
    assert {"calculator", "current_datetime"} <= set(names)
    calculator = next(tool for tool in tools if tool["name"] == "calculator")
    assert calculator["parameters"]["required"] == ["expression"]


def test_providers_catalog(client, headers):
    providers = client.get("/v1/providers", headers=headers).json()["providers"]
    assert {"openai", "openai-compat"} <= set(providers)


def test_catalog_requires_auth(client):
    assert client.get("/v1/tools").status_code == 401
    assert client.get("/v1/providers").status_code == 401


# -- run filters ------------------------------------------------------------------------


def _run(client, headers, agent_id, text="hi", session_id=None):
    payload = {"input": text}
    if session_id:
        payload["session_id"] = session_id
    response = client.post(f"/v1/agents/{agent_id}/runs", json=payload, headers=headers)
    assert response.status_code == 201
    return response.json()


def test_runs_filter_by_status_session_and_order(fake_provider_client, headers, agent, settings):
    http = fake_provider_client
    chat = http.post(f"/v1/agents/{agent['id']}/sessions", json={}, headers=headers).json()
    first = _run(http, headers, agent["id"], "one")
    second = _run(http, headers, agent["id"], "two", session_id=chat["id"])
    with Session(engine_from_settings(settings)) as db:
        failed = crud.get_run(db, first["id"])
        crud.mark_run_finished(db, failed, error="boom")
        db.commit()

    by_status = http.get("/v1/runs", params={"status": "failed"}, headers=headers).json()
    assert [run["id"] for run in by_status["items"]] == [first["id"]]

    by_session = http.get("/v1/runs", params={"session_id": chat["id"]}, headers=headers).json()
    assert [run["id"] for run in by_session["items"]] == [second["id"]]

    newest = http.get("/v1/runs", params={"order": "desc"}, headers=headers).json()
    assert [run["id"] for run in newest["items"]] == [second["id"], first["id"]]


def test_runs_reject_unknown_status(client, headers):
    response = client.get("/v1/runs", params={"status": "exploded"}, headers=headers)
    assert response.status_code == 422


# -- stats ----------------------------------------------------------------------------------


def test_percentile_nearest_rank():
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 0.5) == 50
    assert percentile(values, 0.95) == 95
    assert percentile([7.0], 0.95) == 7.0


def test_stats_on_empty_deployment(client, headers):
    stats = client.get("/v1/stats", headers=headers).json()
    assert stats["runs"]["total"] == 0
    assert stats["error_rate"] is None
    assert stats["latency_ms"]["count"] == 0
    assert stats["latency_ms"]["p95"] is None


def _seed_runs(settings, agent_id):
    """Four runs with known usage and durations: 100, 200, 300 ms + one failure."""
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with Session(engine_from_settings(settings)) as db:
        agent = db.get(AgentRow, agent_id)
        for index, duration in enumerate([100, 200, 300]):
            run = crud.create_run(db, agent=agent, text_input="x", chat_session_id=None)
            crud.mark_run_running(db, run, at=base)
            crud.mark_run_finished(
                db, run, output="ok", usage={"prompt_tokens": 10, "completion_tokens": index}
            )
            run.finished_at = base + timedelta(milliseconds=duration)
            db.add(run)
        failed = crud.create_run(db, agent=agent, text_input="x", chat_session_id=None)
        crud.mark_run_running(db, failed, at=base)
        crud.mark_run_finished(db, failed, error="upstream down")
        failed.finished_at = base + timedelta(milliseconds=1000)
        db.add(failed)
        crud.create_run(db, agent=agent, text_input="x", chat_session_id=None)  # pending
        db.commit()


def test_stats_aggregate_outcomes_tokens_and_latency(client, headers, agent, settings):
    _seed_runs(settings, agent["id"])
    stats = client.get("/v1/stats", params={"agent_id": agent["id"]}, headers=headers).json()
    assert stats["runs"] == {
        "total": 5,
        "pending": 1,
        "running": 0,
        "completed": 3,
        "failed": 1,
    }
    assert stats["error_rate"] == 0.25
    assert stats["tokens"] == {"prompt": 30, "completion": 3, "total": 33}
    latency = stats["latency_ms"]
    assert latency["count"] == 4
    assert latency["p50"] == 200
    assert latency["max"] == 1000
    assert latency["mean"] == 400


def test_stats_since_filter_and_unknown_agent(client, headers, agent, settings):
    _seed_runs(settings, agent["id"])
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    stats = client.get("/v1/stats", params={"since": future}, headers=headers).json()
    assert stats["runs"]["total"] == 0
    missing = client.get("/v1/stats", params={"agent_id": "nope"}, headers=headers)
    assert missing.status_code == 404


@pytest.mark.parametrize("path", ["/v1/stats"])
def test_stats_requires_auth(client, path):
    assert client.get(path).status_code == 401


def _seed_window(settings, agent_id):
    """One completed run per hour, spanning both endpoints of the test window."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ids = []
    with Session(engine_from_settings(settings)) as db:
        row = db.get(AgentRow, agent_id)
        for hour in range(4):
            at = start + timedelta(hours=hour)
            run = crud.create_run(db, agent=row, text_input=f"hour {hour}", chat_session_id=None)
            run.created_at = at
            crud.mark_run_running(db, run, at=at)
            crud.mark_run_finished(db, run, output="ok", usage={"prompt_tokens": hour + 1})
            run.finished_at = at + timedelta(milliseconds=100 * (hour + 1))
            db.add(run)
            ids.append(run.id)
        db.commit()
    return ids


@pytest.mark.parametrize(
    "since",
    ["2026-01-01T04:30:00+03:30", "2025-12-31T20:00:00-05:00", "2026-01-01T01:00:00"],
)
def test_stats_compare_instants_not_local_clock_times(client, headers, agent, settings, since):
    _seed_window(settings, agent["id"])
    stats = client.get("/v1/stats", params={"since": since}, headers=headers).json()
    assert stats["runs"]["total"] == 3
    assert stats["tokens"]["total"] == 9
    assert stats["latency_ms"]["count"] == 3
    assert stats["latency_ms"]["mean"] == 300


def test_one_window_for_history_pagination_and_analytics(client, headers, agent, settings):
    ids = _seed_window(settings, agent["id"])
    scope = {
        "agent_id": agent["id"],
        "since": "2026-01-01T04:30:00+03:30",
        "until": "2026-01-01T03:00:00Z",
    }
    page = client.get(
        "/v1/runs",
        headers=headers,
        params={**scope, "order": "desc", "status": "completed", "offset": 1, "limit": 1},
    ).json()
    assert page["total"] == 2
    assert [row["id"] for row in page["items"]] == [ids[1]]
    stats = client.get("/v1/stats", params=scope, headers=headers).json()
    assert stats["runs"]["completed"] == page["total"]
    assert stats["tokens"]["total"] == 5
    assert stats["latency_ms"]["p95"] == 300
    assert stats["until"] == "2026-01-01T03:00:00Z"


def test_adjacent_windows_do_not_double_count_the_boundary(client, headers, agent, settings):
    ids = _seed_window(settings, agent["id"])
    instant = "2026-01-01T05:30:00+03:30"
    left = client.get("/v1/runs", params={"until": instant}, headers=headers).json()
    right = client.get("/v1/runs", params={"since": instant}, headers=headers).json()
    assert [item["id"] for item in left["items"]] == ids[:2]
    assert [item["id"] for item in right["items"]] == ids[2:]
    before = client.get("/v1/stats", params={"until": instant}, headers=headers).json()
    assert before["runs"]["total"] == 2
    assert before["tokens"]["total"] == 3


@pytest.mark.parametrize("path", ["/v1/runs", "/v1/stats"])
@pytest.mark.parametrize(
    "window",
    [
        {"since": "2026-01-01T04:30:00+03:30", "until": "2026-01-01T01:00:00Z"},
        {"since": "2026-01-01T00:01:00Z", "until": "2026-01-01T00:00:00Z"},
        {"until": "not-a-time"},
        {"since": "0001-01-01T00:00:00+03:30"},
        {"until": "9999-12-31T23:59:59-01:00"},
    ],
)
def test_invalid_window_has_a_validation_envelope(client, headers, path, window):
    response = client.get(path, headers=headers, params=window)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
