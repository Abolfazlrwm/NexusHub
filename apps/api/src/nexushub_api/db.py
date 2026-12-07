"""Database engine and session management.

Engines are cached per URL so repeated dependency calls reuse one pool.
SQLite gets thread-friendly connect args because TestClient and uvicorn
touch the database from different threads, plus WAL and a generous busy
timeout so a long-running agent execution never locks out concurrent
requests. Everything else is passed to SQLAlchemy untouched, so a Postgres
URL works by only changing settings.
"""

from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from . import models  # noqa: F401  (imported so SQLModel.metadata is populated)
from .migrate import upgrade_database
from .settings import Settings


def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    """Enforce FKs and WAL mode on every new file-backed SQLite connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


_engines: dict[str, Engine] = {}
_engines_lock = threading.Lock()


def get_engine(database_url: str) -> Engine:
    """Return the shared engine for a database URL, building it once."""
    with _engines_lock:
        engine = _engines.get(database_url)
        if engine is None:
            engine = _engines[database_url] = _build_engine(database_url)
        return engine


def dispose_engine(database_url: str) -> None:
    """Close the pooled connections of an engine and forget it.

    Called at application shutdown so a stopping worker releases its
    database connections instead of leaving them to the garbage collector.
    """
    with _engines_lock:
        engine = _engines.pop(database_url, None)
    if engine is not None:
        engine.dispose()


def _build_engine(database_url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if database_url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    engine = create_engine(database_url, **kwargs)
    if is_sqlite and "poolclass" not in kwargs:
        event.listens_for(engine, "connect")(_sqlite_pragmas)
    return engine


def engine_from_settings(settings: Settings) -> Engine:
    """Resolve the engine for a settings object."""
    return get_engine(settings.database_url)


def init_db(engine: Engine) -> None:
    """Bring the schema to the latest migration (creating it if needed)."""
    upgrade_database(engine)


def open_session(engine: Engine) -> Session:
    """Open a session against ``engine``; caller closes it."""
    return Session(engine)
