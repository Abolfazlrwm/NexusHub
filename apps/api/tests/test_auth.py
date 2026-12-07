"""Bearer api key authentication."""

from __future__ import annotations


def test_missing_key_is_401(client):
    response = client.get("/v1/agents")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_invalid_key_is_401(client):
    response = client.get("/v1/agents", headers={"Authorization": "Bearer nx_wrong"})
    assert response.status_code == 401


def test_revoked_key_is_403(client, headers):
    keys = client.get("/v1/api-keys", headers=headers).json()
    key_id = keys[0]["id"]
    # A second active key must exist: the last active key cannot be revoked.
    client.post("/v1/api-keys", json={"name": "spare"}, headers=headers)
    response = client.delete(f"/v1/api-keys/{key_id}", headers=headers)
    assert response.status_code == 204
    response = client.get("/v1/agents", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_first_key_bootstraps_without_auth(client):
    response = client.post("/v1/api-keys", json={"name": "bootstrap"})
    assert response.status_code == 201


def test_second_key_requires_auth(client):
    client.post("/v1/api-keys", json={"name": "bootstrap"})
    response = client.post("/v1/api-keys", json={"name": "sneaky"})
    assert response.status_code == 401


def test_second_key_with_auth_succeeds(client, headers):
    response = client.post("/v1/api-keys", json={"name": "second"}, headers=headers)
    assert response.status_code == 201
    keys = client.get("/v1/api-keys", headers=headers).json()
    assert len(keys) == 2


def test_revoking_keys_never_reopens_bootstrap(client, headers):
    """Regression: revoking every key used to re-open unauthenticated minting."""
    spare = client.post("/v1/api-keys", json={"name": "spare"}, headers=headers).json()
    spare_headers = {"Authorization": f"Bearer {spare['key']}"}
    original = client.get("/v1/api-keys", headers=headers).json()[0]
    response = client.delete(f"/v1/api-keys/{original['id']}", headers=spare_headers)
    assert response.status_code == 204

    response = client.post("/v1/api-keys", json={"name": "intruder"})
    assert response.status_code == 401


def test_last_active_key_cannot_be_revoked(client, headers):
    keys = client.get("/v1/api-keys", headers=headers).json()
    response = client.delete(f"/v1/api-keys/{keys[0]['id']}", headers=headers)
    assert response.status_code == 409
    assert "last active" in response.json()["error"]["message"]
    # ... and the key keeps working.
    assert client.get("/v1/agents", headers=headers).status_code == 200


def test_bootstrap_can_be_disabled(tmp_path):
    from fastapi.testclient import TestClient

    from nexushub_api.main import create_app
    from nexushub_api.settings import Settings

    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/locked.db",
        allow_key_bootstrap=False,
        _env_file=None,
    )
    with TestClient(create_app(settings)) as http:
        response = http.post("/v1/api-keys", json={"name": "first"})
    assert response.status_code == 401


def test_last_used_at_is_tracked(client, headers):
    client.get("/v1/agents", headers=headers)
    keys = client.get("/v1/api-keys", headers=headers).json()
    assert keys[0]["last_used_at"] is not None
