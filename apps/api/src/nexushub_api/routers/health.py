"""Liveness, readiness and version endpoints (unauthenticated)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .. import __version__
from ..deps import SessionDep

router = APIRouter(tags=["meta"])


@router.get("/healthz")
def health() -> dict[str, str]:
    """Process is up. Used by docker healthchecks and load balancers."""
    return {"status": "ok"}


@router.get(
    "/readyz",
    responses={503: {"description": "The database is unreachable"}},
)
def ready(session: SessionDep) -> JSONResponse:
    """Ready to serve: the database answers a trivial query.

    Use this for orchestrator readiness checks; ``/healthz`` stays a pure
    liveness probe so a database outage does not restart healthy workers.
    """
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "not_ready", "message": "database unavailable"}},
        )
    return JSONResponse(content={"status": "ready", "database": "ok"})


@router.get("/version")
def version() -> dict[str, str]:
    return {"service": "nexushub-api", "version": __version__}
