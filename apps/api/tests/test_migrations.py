"""Schema migrations: fresh installs, v0.2 upgrades and model/schema parity."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlmodel import SQLModel

from nexushub_api.cli import main
from nexushub_api.migrate import (
    alembic_config,
    current_revision,
    head_revision,
    upgrade_database,
)

_created = []


@pytest.fixture(autouse=True)
def _dispose_test_engines():
    yield
    while _created:
        _created.pop().dispose()


def _engine(tmp_path, name="m.db"):
    engine = create_engine(f"sqlite:///{tmp_path}/{name}")
    _created.append(engine)
    return engine


def _indexes(engine, table):
    return {index["name"] for index in inspect(engine).get_indexes(table)}


def test_fresh_database_is_built_to_head(tmp_path):
    engine = _engine(tmp_path)
    assert current_revision(engine) is None
    assert upgrade_database(engine) == head_revision()
    assert {"agents", "api_keys", "chat_sessions", "messages", "runs"} <= set(
        inspect(engine).get_table_names()
    )


def test_migrated_schema_matches_the_models(tmp_path):
    """Any model change without a migration fails here."""
    engine = _engine(tmp_path)
    upgrade_database(engine)
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": False})
        assert compare_metadata(context, SQLModel.metadata) == []


def test_v02_database_is_stamped_and_upgraded_without_data_loss(tmp_path):
    engine = _engine(tmp_path)
    # Recreate a v0.2 database: the baseline schema without alembic_version.
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0001")
        connection.execute(text("DROP TABLE alembic_version"))
        connection.execute(
            text(
                "INSERT INTO agents (id, name, description, provider, model, system_prompt,"
                " temperature, max_iterations, provider_config, created_at, updated_at)"
                " VALUES ('a1', 'legacy', '', 'openai-compat', 'm', '', 0.7, 8, '{}',"
                " '2026-11-01 00:00:00', '2026-11-01 00:00:00')"
            )
        )
    assert "ix_runs_status" not in _indexes(engine, "runs")

    assert upgrade_database(engine) == head_revision()

    with engine.connect() as connection:
        names = connection.execute(text("SELECT name FROM agents")).scalars().all()
    assert names == ["legacy"]
    assert {"ix_runs_status", "ix_runs_agent_id_created_at", "ix_runs_created_at"} <= _indexes(
        engine, "runs"
    )


def test_upgrade_is_idempotent(tmp_path):
    engine = _engine(tmp_path)
    first = upgrade_database(engine)
    assert upgrade_database(engine) == first


def test_index_migration_is_reversible(tmp_path):
    engine = _engine(tmp_path)
    upgrade_database(engine)
    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0001")
    assert "ix_runs_status" not in _indexes(engine, "runs")
    assert current_revision(engine) == "0001"
    upgrade_database(engine)
    assert "ix_runs_status" in _indexes(engine, "runs")


def test_autogenerate_renders_portable_types():
    """Generated migrations use plain SQLAlchemy types, not sqlmodel internals."""
    import importlib.util
    from pathlib import Path

    from sqlmodel.sql.sqltypes import AutoString

    import nexushub_api

    env_path = Path(nexushub_api.__file__).parent / "migrations" / "env.py"
    source = env_path.read_text(encoding="utf-8")
    from typing import Any, Literal

    from alembic.autogenerate.api import AutogenContext

    namespace: dict = {"Any": Any, "Literal": Literal, "AutogenContext": AutogenContext}
    # Execute only the pure helper, not the module's run_migrations() call.
    helper = source[source.index("_PORTABLE_TYPES") : source.index("def _configure")]
    exec(compile(helper, str(env_path), "exec"), namespace)
    assert namespace["render_item"]("type", AutoString(), None) == "sa.String()"
    assert namespace["render_item"]("column", object(), None) is False
    assert importlib.util.find_spec("alembic") is not None


def test_cli_migrate_and_check(tmp_path, capsys):
    url = f"sqlite:///{tmp_path}/cli.db"
    exit_code = main(["--database-url", url, "migrate", "--check"])
    assert exit_code == 1
    exit_code = main(["--database-url", url, "migrate"])
    assert exit_code == 0
    assert "migrated database" in capsys.readouterr().out
    exit_code = main(["--database-url", url, "migrate", "--check"])
    assert exit_code == 0
    assert "up to date" in capsys.readouterr().out


def test_auto_migrate_can_be_disabled(tmp_path):
    from fastapi.testclient import TestClient

    from nexushub_api.main import create_app
    from nexushub_api.settings import Settings

    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/manual.db", auto_migrate=False, _env_file=None
    )
    with TestClient(create_app(settings)) as http:
        assert http.get("/healthz").status_code == 200
    assert inspect(_engine(tmp_path, "manual.db")).get_table_names() == []
