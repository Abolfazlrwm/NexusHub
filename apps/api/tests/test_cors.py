"""CORS policy for browser clients (the dashboard)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from nexushub_api.main import create_app
from nexushub_api.settings import Settings

ORIGIN = "http://localhost:3000"


def test_preflight_allows_bearer_header(client):
    response = client.options(
        "/v1/agents",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in response.headers


def test_run_id_header_is_exposed(client):
    response = client.get("/healthz", headers={"Origin": ORIGIN})
    assert "X-Run-Id" in response.headers["access-control-expose-headers"]


def test_wildcard_origin_never_grants_credentials(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/cors.db", cors_origins=["*"], _env_file=None
    )
    with TestClient(create_app(settings)) as http:
        response = http.get(
            "/healthz", headers={"Origin": "https://evil.example", "Cookie": "a=b"}
        )
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


def test_unlisted_origin_gets_no_cors_grant(client):
    response = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
