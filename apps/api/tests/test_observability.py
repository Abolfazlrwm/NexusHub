"""Request correlation ids and the readiness probe."""

from __future__ import annotations

# -- request ids ------------------------------------------------------------------


def test_every_response_has_a_request_id(client):
    response = client.get("/healthz")
    assert len(response.headers["x-request-id"]) == 32


def test_well_formed_client_request_id_is_reused(client):
    response = client.get("/healthz", headers={"X-Request-ID": "trace-abc.123"})
    assert response.headers["x-request-id"] == "trace-abc.123"


def test_malformed_client_request_id_is_replaced(client):
    response = client.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})
    assert response.headers["x-request-id"] != "bad id\twith spaces"


def test_error_envelope_carries_the_request_id(client):
    response = client.get("/v1/agents", headers={"X-Request-ID": "req-42"})
    assert response.status_code == 401
    assert response.json()["error"]["request_id"] == "req-42"


# -- readiness -----------------------------------------------------------------------


def test_readyz_checks_the_database(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_readyz_reports_an_unreachable_database(client, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session as SqlSession

    def broken(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("down"))

    monkeypatch.setattr(SqlSession, "execute", broken)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "not_ready"
