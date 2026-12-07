"""Framework errors in the envelope, body size limit and security headers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nexushub_api.main import create_app
from nexushub_api.settings import Settings


def test_unknown_route_uses_the_envelope(client):
    response = client.get("/v1/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["x-request-id"]


def test_wrong_method_uses_the_envelope_and_keeps_allow(client):
    response = client.put("/v1/agents")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["allow"] == "POST"


def test_malformed_json_has_a_readable_message(client):
    response = client.post(
        "/v1/api-keys", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "body: request body is not valid JSON"


@pytest.fixture
def small_limit_client(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/limit.db", max_request_bytes=1024, _env_file=None
    )
    with TestClient(create_app(settings)) as http:
        yield http


def test_declared_oversized_body_is_refused_before_reading(small_limit_client):
    response = small_limit_client.post(
        "/v1/api-keys", content=b"x" * 5000, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "payload_too_large"
    assert "1024-byte" in error["message"]
    assert error["request_id"] == response.headers["x-request-id"]


def test_chunked_oversized_body_is_cut_off(small_limit_client):
    def chunks():
        for _ in range(10):
            yield b"y" * 512

    response = small_limit_client.post(
        "/v1/api-keys", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_bodies_under_the_limit_pass(small_limit_client):
    response = small_limit_client.post("/v1/api-keys", json={"name": "fits"})
    assert response.status_code == 201


def test_limit_zero_disables_the_check(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/nolimit.db", max_request_bytes=0, _env_file=None
    )
    with TestClient(create_app(settings)) as http:
        response = http.post("/v1/api-keys", json={"name": "n" * 70})
    assert response.status_code == 201


def test_security_headers_on_every_response(client):
    for path in ("/healthz", "/v1/agents", "/nope"):
        headers = client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"


def test_api_responses_are_never_cached(client):
    created = client.post("/v1/api-keys", json={"name": "k"})
    assert created.headers["cache-control"] == "no-store"  # carries a plaintext key
    assert "cache-control" not in client.get("/healthz").headers


def test_streams_keep_their_own_cache_policy(fake_provider_client, headers, agent):
    with fake_provider_client.stream(
        "POST", f"/v1/agents/{agent['id']}/runs/stream", json={"input": "hi"}, headers=headers
    ) as response:
        "".join(response.iter_text())
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"
