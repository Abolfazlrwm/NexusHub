"""Shared FastAPI dependencies.

Dependencies are the seam between HTTP and the rest of the app: tests
override them (``app.dependency_overrides``) to inject a throwaway
database or a fake provider factory without monkey-patching modules.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, Query, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from nexusagent import ChatProvider, ProviderRegistry
from sqlmodel import Session

from . import crud
from .db import engine_from_settings, open_session
from .errors import ApiError, ForbiddenError, RateLimitedError, UnauthorizedError
from .metrics import GatewayMetrics
from .models import ApiKey, utcnow
from .pagination import clamp_pagination
from .ratelimit import RateLimiter, retry_after_header
from .security import hash_api_key
from .settings import Settings

#: Builds a chat provider from a registered name plus per-agent settings.
ProviderFactory = Callable[..., ChatProvider]

_bearer = HTTPBearer(auto_error=False)

#: Raw ``Authorization: Bearer`` credentials, or ``None`` when absent.
CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)]


def get_settings(request: Request) -> Settings:
    """Read settings from app state, so ``create_app(settings)`` owns config."""
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_db_session(settings: SettingsDep) -> Iterator[Session]:
    session = open_session(engine_from_settings(settings))
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_db_session)]


def get_provider_factory() -> ProviderFactory:
    """Default provider construction goes through the engine registry."""
    return ProviderRegistry.create


ProviderFactoryDep = Annotated[ProviderFactory, Depends(get_provider_factory)]


def page_params(
    settings: SettingsDep,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[int, int]:
    """Common ``limit``/``offset`` query parameters, bounded.

    ``limit`` defaults to the deployment's ``default_page_size`` setting so
    operators can size pages without code changes.
    """
    return clamp_pagination(settings.default_page_size if limit is None else limit, offset)


PageParams = Annotated[tuple[int, int], Depends(page_params)]


def run_window(
    since: Annotated[
        datetime | None, Query(description="ISO 8601 creation time (inclusive).")
    ] = None,
    until: Annotated[
        datetime | None, Query(description="ISO 8601 creation time (exclusive).")
    ] = None,
) -> tuple[datetime | None, datetime | None]:
    """One half-open UTC window for history and stats, independent of server timezone."""

    def utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        try:
            return value.astimezone(timezone.utc)
        except OverflowError as exc:
            raise ApiError(
                "Run window is outside the UTC datetime range.",
                status_code=422,
                code="validation_error",
            ) from exc

    start, end = utc(since), utc(until)
    if start is not None and end is not None and start >= end:
        raise ApiError("since must precede until.", status_code=422, code="validation_error")
    return start, end


RunWindow = Annotated[tuple[datetime | None, datetime | None], Depends(run_window)]


#: ``last_used_at`` is refreshed at most this often per key. Writing it on
#: every request turned each authenticated read into a database write
#: (and, on SQLite, a trip through the single writer lock).
LAST_USED_RESOLUTION = timedelta(seconds=60)


def _needs_touch(last_used_at: datetime | None, now: datetime) -> bool:
    if last_used_at is None:
        return True
    if last_used_at.tzinfo is None:  # SQLite returns naive UTC datetimes
        last_used_at = last_used_at.replace(tzinfo=timezone.utc)
    return now - last_used_at >= LAST_USED_RESOLUTION


def check_api_key(credentials: CredentialsDep, session: SessionDep) -> ApiKey:
    """Validate raw bearer credentials and return the stored key row.

    Raises 401 for missing or unknown keys and 403 for revoked ones.
    Touches ``last_used_at`` (at minute resolution) so operators can spot
    dead credentials.
    """
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("missing bearer api key")
    key = crud.find_api_key_by_hash(session, hash_api_key(credentials.credentials))
    if key is None:
        raise UnauthorizedError("invalid api key")
    if key.revoked_at is not None:
        raise ForbiddenError("api key has been revoked")
    now = utcnow()
    if _needs_touch(key.last_used_at, now):
        key.last_used_at = now
        session.add(key)
        session.commit()
    return key


def _enforce(
    limiter: RateLimiter | None, key: ApiKey, what: str, metrics: GatewayMetrics | None
) -> None:
    if limiter is None:
        return
    wait = limiter.acquire(key.id)
    if wait is not None:
        if metrics is not None:
            metrics.rate_limited.labels(budget=what).inc()
        raise RateLimitedError(
            f"{what} rate limit of {limiter.per_minute}/minute exceeded for this api key",
            headers={"Retry-After": retry_after_header(wait)},
        )


def _metrics(request: Request) -> GatewayMetrics | None:
    return getattr(request.app.state, "metrics", None)


def require_api_key(
    request: Request, credentials: CredentialsDep, session: SessionDep
) -> ApiKey:
    """Authenticate the caller and charge the per-key request budget."""
    key = check_api_key(credentials, session)
    state = request.app.state
    _enforce(getattr(state, "request_limiter", None), key, "request", _metrics(request))
    return key


ApiKeyDep = Annotated[ApiKey, Depends(require_api_key)]


def charge_run_budget(request: Request, key: ApiKeyDep) -> ApiKey:
    """Additionally charge the (smaller) per-key run-creation budget."""
    _enforce(getattr(request.app.state, "run_limiter", None), key, "run", _metrics(request))
    return key
