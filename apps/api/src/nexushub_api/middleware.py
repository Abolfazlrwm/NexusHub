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

import json
import logging
import re
import time
import uuid
from typing import Any

from starlette.exceptions import HTTPException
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


#: Headers added to every response. The API serves JSON only, so the
#: browser hardening is cheap: no MIME sniffing, no framing, no referrer
#: leakage. (No CSP: it would break the bundled Swagger UI at /docs.)
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
)


class RequestContextMiddleware:
    """Attach a request id and security headers to every HTTP exchange.

    API responses (``/v1``) also default to ``Cache-Control: no-store``:
    they can carry freshly minted keys and private data, and must never be
    stored by browsers or shared caches.
    """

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

        is_api = str(scope.get("path", "")).startswith("/v1")

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                headers.extend(h for h in SECURITY_HEADERS if h[0] not in present)
                if is_api and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            method = scope.get("method", "-")
            path = scope.get("path", "-")
            access_log.info(
                "%s %s %s %.1fms request_id=%s",
                method,
                path,
                status_holder["status"],
                duration_ms,
                request_id,
                extra={
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "status": status_holder["status"],
                    "duration_ms": duration_ms,
                },
            )


class BodySizeLimitMiddleware:
    """Reject request bodies above ``max_bytes`` with 413 before parsing them.

    A declared ``Content-Length`` above the limit is refused immediately;
    chunked bodies are counted as they stream in and cut off at the limit,
    so an oversized payload is never buffered or JSON-parsed in full.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > self.max_bytes:
                    await self._reject(scope, send)
                    return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # Surfaces through FastAPI's body reader as an HTTP
                    # error, answered with the standard envelope.
                    raise HTTPException(status_code=413, detail=self._message())
            return message

        await self.app(scope, limited_receive, send)

    def _message(self) -> str:
        return f"request body exceeds the {self.max_bytes}-byte limit"

    async def _reject(self, scope: Scope, send: Send) -> None:
        request_id = scope.get("state", {}).get("request_id")
        error: dict[str, Any] = {"code": "payload_too_large", "message": self._message()}
        if request_id:
            error["request_id"] = request_id
        body = json.dumps({"error": error}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
