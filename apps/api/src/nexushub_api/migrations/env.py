"""Alembic environment.

The gateway runs migrations programmatically (see ``nexushub_api.migrate``)
and hands over an open connection through ``config.attributes``. When that
is absent — e.g. a developer running ``alembic`` directly — the URL comes
from ``NEXUS_DATABASE_URL`` via the regular settings.
"""

from __future__ import annotations

from alembic import context
from sqlmodel import SQLModel

from nexushub_api import models  # noqa: F401  (populates SQLModel.metadata)

target_metadata = SQLModel.metadata


def _configure(**kwargs: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        # SQLite cannot ALTER most constraints in place; batch mode rebuilds
        # tables transparently and is a no-op on Postgres.
        render_as_batch=True,
        compare_type=True,
        **kwargs,  # type: ignore[arg-type]
    )


def run_migrations() -> None:
    connection = context.config.attributes.get("connection")
    if context.is_offline_mode():
        from nexushub_api.settings import Settings

        _configure(url=Settings().database_url, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    if connection is None:
        from nexushub_api.db import get_engine
        from nexushub_api.settings import Settings

        with get_engine(Settings().database_url).connect() as owned:
            _configure(connection=owned)
            with context.begin_transaction():
                context.run_migrations()
            owned.commit()
        return
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
