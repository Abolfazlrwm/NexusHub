"""Prometheus scrape endpoint (mounted only when metrics are enabled)."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Request, Response

from ..errors import UnauthorizedError

router = APIRouter(tags=["meta"])


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    """Prometheus text exposition of the gateway's metrics."""
    token = request.app.state.settings.metrics_token
    if token:
        supplied = request.headers.get("authorization", "")
        expected = f"Bearer {token}"
        # Constant-time comparison: the token guards operational data.
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            raise UnauthorizedError("metrics require the configured bearer token")
    body, content_type = request.app.state.metrics.render()
    return Response(content=body, media_type=content_type)
