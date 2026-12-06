"""Request correlation and access logging (pure ASGI, streaming-safe).

Every response carries an ``X-Request-ID``. A well-formed id sent by the
client or a proxy is reused so one id follows a request across systems;
otherwise a fresh one is generated. The id is stored on
``request.state.request_id`` (error envelopes include it) and written to
the ``nexushub_api.access`` log together with method, path, status and
duration.

A pure ASGI middleware is used instead of ``BaseHTTPMiddleware`` so SSE
responses stream through untouched and cancellation reaches the endpoint.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "x-request-id"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

access_log = logging.getLogger("nexushub_api.access")


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == REQUEST_ID_HEADER.encode():
            candidate = value.decode("latin-1")
            return candidate if _VALID_REQUEST_ID.match(candidate) else None
    return None


class RequestContextMiddleware:
    """Attach a request id to every HTTP exchange and log its outcome."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or uuid.uuid4().hex
        state: dict[str, Any] = scope.setdefault("state", {})
        state["request_id"] = request_id
        started = time.perf_counter()
        status_holder = {"status": 500}

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            access_log.info(
                "%s %s %s %.1fms request_id=%s",
                scope.get("method", "-"),
                scope.get("path", "-"),
                status_holder["status"],
                (time.perf_counter() - started) * 1000,
                request_id,
            )
