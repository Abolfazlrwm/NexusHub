"""Prometheus metrics endpoint."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from api_fakes import FakeProvider
from nexushub_api.deps import get_provider_factory
from nexushub_api.main import create_app
from nexushub_api.settings import Settings


def _client(tmp_path, **overrides):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/metrics.db",
        metrics_enabled=True,
        _env_file=None,
        **overrides,
    )
    app = create_app(settings)
    app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: FakeProvider(**kwargs)
    )
    return TestClient(app)


def sample(text: str, name: str, **labels: str) -> float:
    """Value of one sample in the Prometheus text format (0 when absent)."""
    for line in text.splitlines():
        if not line.startswith(name + "{") and line.split(" ")[0] != name:
            continue
        if all(f'{key}="{value}"' in line for key, value in labels.items()):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


def test_metrics_are_disabled_by_default(client):
    assert client.get("/metrics").status_code == 404


def test_http_runs_tokens_and_build_info(tmp_path):
    with _client(tmp_path, run_rate_limit_per_minute=2) as http:
        key = http.post("/v1/api-keys", json={"name": "k"}).json()["key"]
        headers = {"Authorization": f"Bearer {key}"}
        agent = http.post("/v1/agents", json={"name": "a"}, headers=headers).json()
        http.get(f"/v1/agents/{agent['id']}", headers=headers)
        http.post(f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers)
        with http.stream(
            "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
        ) as response:
            "".join(response.iter_text())
        http.post(f"/v1/agents/{agent['id']}/runs", json={"input": "hi"}, headers=headers)  # 429
        body = http.get("/metrics").text

    assert sample(body, "nexushub_build_info", version=__import__("nexushub_api").__version__) == 1
    # Route templates, not raw ids, keep cardinality bounded.
    assert sample(
        body,
        "nexushub_http_requests_total",
        method="GET",
        route="/v1/agents/{agent_id}",
        status="200",
    ) == 1
    assert agent["id"] not in body
    assert sample(body, "nexushub_runs_total", status="completed", mode="sync") == 1
    assert sample(body, "nexushub_runs_total", status="completed", mode="stream") == 1
    assert sample(body, "nexushub_run_tokens_total", kind="prompt") == 4
    assert sample(body, "nexushub_rate_limited_requests_total", budget="run") == 1
    assert sample(body, "nexushub_run_duration_seconds_count", mode="sync") == 1
    assert re.search(r'nexushub_http_request_duration_seconds_bucket\{.*le="\+Inf"', body)


def test_scrapes_do_not_count_themselves(tmp_path):
    with _client(tmp_path) as http:
        for _ in range(3):
            body = http.get("/metrics").text
    assert 'route="/metrics"' not in body


def test_unknown_routes_share_one_label(tmp_path):
    with _client(tmp_path) as http:
        http.get("/nope/1")
        http.get("/nope/2")
        body = http.get("/metrics").text
    assert sample(body, "nexushub_http_requests_total", route="unmatched", status="404") == 2


@pytest.mark.parametrize(
    ("auth", "status"),
    [(None, 401), ("Bearer wrong", 401), ("Bearer s3cret-token", 200)],
)
def test_metrics_token(tmp_path, auth, status):
    with _client(tmp_path, metrics_token="s3cret-token") as http:
        headers = {"Authorization": auth} if auth else {}
        response = http.get("/metrics", headers=headers)
    assert response.status_code == status
    if status == 200:
        assert response.headers["content-type"].startswith("text/plain")


def test_metrics_endpoint_is_not_in_the_openapi_schema(tmp_path):
    with _client(tmp_path) as http:
        assert "/metrics" not in http.get("/openapi.json").json()["paths"]
