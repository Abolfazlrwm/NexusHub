"""Prometheus metrics for the gateway (opt-in: ``NEXUS_METRICS_ENABLED``).

Every app instance owns its own registry, so test apps and multiple apps
in one process never collide. HTTP metrics are labelled with the route
*template* (``/v1/agents/{agent_id}``), never the raw path, which keeps
label cardinality bounded no matter how many ids clients send.

Metrics are per process: with several uvicorn workers each worker exposes
its own series and Prometheus should scrape them individually (or the
deployment should run one worker per container, as the image defaults to).
"""

from __future__ import annotations

import re
import time
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__

_LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)
_RUN_BUCKETS = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30, 60, 120, 300)


class GatewayMetrics:
    """The gateway's metric families, bound to one registry."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        self.http_requests = Counter(
            "nexushub_http_requests",
            "HTTP requests by method, route template and status code.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.http_duration = Histogram(
            "nexushub_http_request_duration_seconds",
            "HTTP request duration (until the response body is complete).",
            ["method", "route"],
            buckets=_LATENCY_BUCKETS,
            registry=self.registry,
        )
        self.runs = Counter(
            "nexushub_runs",
            "Finished agent runs by outcome and mode (sync or stream).",
            ["status", "mode"],
            registry=self.registry,
        )
        self.run_duration = Histogram(
            "nexushub_run_duration_seconds",
            "Wall-clock duration of finished agent runs.",
            ["mode"],
            buckets=_RUN_BUCKETS,
            registry=self.registry,
        )
        self.tokens = Counter(
            "nexushub_run_tokens",
            "Provider tokens consumed by finished runs.",
            ["kind"],
            registry=self.registry,
        )
        self.rate_limited = Counter(
            "nexushub_rate_limited_requests",
            "Requests rejected by a per-key rate limit.",
            ["budget"],
            registry=self.registry,
        )
        build = Gauge(
            "nexushub_build_info",
            "Gateway build information.",
            ["version"],
            registry=self.registry,
        )
        build.labels(version=__version__).set(1)

    def record_run(self, run: Any, mode: str) -> None:
        """Record a finished run row (``status``, timings and ``usage``)."""
        self.runs.labels(status=run.status, mode=mode).inc()
        if run.started_at is not None and run.finished_at is not None:
            elapsed = (run.finished_at - run.started_at).total_seconds()
            self.run_duration.labels(mode=mode).observe(max(0.0, elapsed))
        usage = run.usage or {}
        for kind in ("prompt", "completion"):
            tokens = int(usage.get(f"{kind}_tokens", 0) or 0)
            if tokens:
                self.tokens.labels(kind=kind).inc(tokens)

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST


class RouteTemplates:
    """Map concrete request paths to the app's route templates.

    Built once, lazily, from the application's own OpenAPI schema, which
    lists every public route with its full prefix. That is independent of
    how a given FastAPI version stores routers in the ASGI scope.
    """

    def __init__(self) -> None:
        self._patterns: list[tuple[re.Pattern[str], str]] | None = None

    def resolve(self, scope: Scope) -> str:
        if self._patterns is None:
            self._patterns = self._compile(scope["app"].openapi().get("paths", {}))
        path = scope.get("path", "")
        for pattern, template in self._patterns:
            if pattern.fullmatch(path):
                return template
        return "unmatched"

    @staticmethod
    def _compile(paths: dict[str, Any]) -> list[tuple[re.Pattern[str], str]]:
        compiled = []
        for template in paths:
            regex = re.sub(r"\\\{[^/]+?\\\}", "[^/]+", re.escape(template))
            compiled.append((re.compile(regex), template))
        # Literal segments win over parameters (fewer placeholders first).
        compiled.sort(key=lambda item: item[1].count("{"))
        return compiled


class MetricsMiddleware:
    """Count requests and time them until the last body chunk is sent."""

    def __init__(self, app: ASGIApp, metrics: GatewayMetrics) -> None:
        self.app = app
        self.metrics = metrics
        self.templates = RouteTemplates()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = {"code": 500}

        async def observe(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            if scope.get("path") != "/metrics":  # scrapes should not dominate the series
                route = self.templates.resolve(scope)
                method = scope.get("method", "-")
                self.metrics.http_requests.labels(
                    method=method, route=route, status=str(status["code"])
                ).inc()
                self.metrics.http_duration.labels(method=method, route=route).observe(
                    time.perf_counter() - started
                )
