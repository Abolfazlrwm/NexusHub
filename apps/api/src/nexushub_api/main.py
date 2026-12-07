"""The FastAPI application factory.

``create_app`` composes settings, database, routers and error handlers so
tests and deployments can build isolated instances; the module-level
``app`` is what ``uvicorn nexushub_api.main:app`` expects.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .db import dispose_engine, engine_from_settings, init_db
from .errors import register_exception_handlers
from .metrics import GatewayMetrics, MetricsMiddleware
from .middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from .ratelimit import RateLimiter
from .routers import agents, api_keys, catalog, health, runs, sessions, stats
from .routers import metrics as metrics_router
from .settings import Settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    if settings.auto_migrate:
        init_db(engine_from_settings(settings))
    try:
        yield
    finally:
        dispose_engine(settings.database_url)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a configured application instance."""
    settings = settings or Settings()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="REST and SSE access to nexusagent agents.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.request_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.run_limiter = RateLimiter(settings.run_rate_limit_per_minute)
    app.state.metrics = GatewayMetrics() if settings.metrics_enabled else None

    # Authentication is a bearer header, never a cookie, so credentialed
    # CORS is unnecessary — and with a wildcard origin it would let any
    # site make credentialed calls. Only what the API uses is allowed.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Run-Id", "X-Request-ID"],
    )

    # Outermost user middleware: every response it sees gets a request id.
    # Unhandled-exception 500s are produced outside it (by Starlette's
    # ServerErrorMiddleware); their handler adds the header itself.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    if app.state.metrics is not None:
        # Outermost: timings include every other middleware.
        app.add_middleware(MetricsMiddleware, metrics=app.state.metrics)

    register_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(api_keys.router, prefix="/v1")
    app.include_router(agents.router, prefix="/v1")
    app.include_router(sessions.router, prefix="/v1")
    app.include_router(runs.router, prefix="/v1")
    app.include_router(stats.router, prefix="/v1")
    app.include_router(catalog.router, prefix="/v1")
    if app.state.metrics is not None:
        app.include_router(metrics_router.router)

    return app


app = create_app()
