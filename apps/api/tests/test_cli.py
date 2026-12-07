"""The operator CLI shares the database and key rules with the server."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nexushub_api.cli import main
from nexushub_api.main import create_app
from nexushub_api.settings import Settings


@pytest.fixture
def database_url(tmp_path):
    return f"sqlite:///{tmp_path}/cli.db"


def run_cli(database_url, *args):
    return main(["--database-url", database_url, *args])


def test_create_key_prints_a_working_key(database_url, capsys):
    exit_code = run_cli(database_url, "create-key", "ops")
    assert exit_code == 0
    plaintext = capsys.readouterr().out.strip()
    assert plaintext.startswith("nx_")

    settings = Settings(database_url=database_url, _env_file=None)
    with TestClient(create_app(settings)) as http:
        ok = http.get("/v1/agents", headers={"Authorization": f"Bearer {plaintext}"})
        # A CLI-minted key closes the unauthenticated bootstrap window.
        bootstrap = http.post("/v1/api-keys", json={"name": "intruder"})
    assert ok.status_code == 200
    assert bootstrap.status_code == 401


def test_list_keys_never_prints_secrets(database_url, capsys):
    run_cli(database_url, "create-key", "first")
    plaintext = capsys.readouterr().out.strip()
    exit_code = run_cli(database_url, "list-keys")
    assert exit_code == 0
    listing = capsys.readouterr().out
    assert "first" in listing
    assert "active" in listing
    assert plaintext not in listing


def test_list_keys_on_empty_database(database_url, capsys):
    exit_code = run_cli(database_url, "list-keys")
    assert exit_code == 0
    assert "no api keys" in capsys.readouterr().out


def test_revoke_key_rules(database_url, capsys):
    run_cli(database_url, "create-key", "one")
    run_cli(database_url, "create-key", "two")
    capsys.readouterr()
    settings = Settings(database_url=database_url, _env_file=None)
    from sqlmodel import Session

    from nexushub_api import crud
    from nexushub_api.db import engine_from_settings

    with Session(engine_from_settings(settings)) as session:
        first, second = (key.id for key in crud.list_api_keys(session))

    exit_code = run_cli(database_url, "revoke-key", first)
    assert exit_code == 0
    # The remaining key is the last active one and is protected.
    exit_code = run_cli(database_url, "revoke-key", second)
    assert exit_code == 1
    assert "last active" in capsys.readouterr().err
    exit_code = run_cli(database_url, "revoke-key", "missing")
    assert exit_code == 1
