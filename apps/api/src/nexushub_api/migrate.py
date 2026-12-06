"""Schema migrations, run programmatically (no alembic.ini needed).

``upgrade_database`` brings any database to the latest revision:

- a fresh database is built by running every migration;
- a database created by v0.2.x (tables present, no ``alembic_version``)
  is recognised as the baseline revision ``0001`` and stamped before the
  newer migrations run, so existing data is kept;
- an up-to-date database is left untouched.

Migrations only ever move forward here; downgrades are available through
Alembic directly for operators who need them.
"""

from __future__ import annotations

import logging
from importlib.resources import files

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger(__name__)

#: Revision describing the schema v0.2.x created with ``create_all``.
BASELINE_REVISION = "0001"
_LEGACY_MARKER_TABLE = "agents"


def alembic_config(connection: Connection | None = None) -> Config:
    """An Alembic config pointing at the migrations shipped in this package."""
    config = Config()
    config.set_main_option("script_location", str(files("nexushub_api") / "migrations"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:  # pragma: no cover - the package always ships migrations
        raise RuntimeError("no migrations found")
    return head


def current_revision(engine: Engine) -> str | None:
    """The revision the database is at, or ``None`` if it was never stamped."""
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def upgrade_database(engine: Engine, revision: str = "head") -> str | None:
    """Migrate ``engine`` to ``revision``; return the resulting revision."""
    with engine.begin() as connection:
        config = alembic_config(connection)
        tables = set(inspect(connection).get_table_names())
        if "alembic_version" not in tables and _LEGACY_MARKER_TABLE in tables:
            logger.info("existing v0.2 schema detected; stamping baseline %s", BASELINE_REVISION)
            command.stamp(config, BASELINE_REVISION)
        command.upgrade(config, revision)
    return current_revision(engine)
