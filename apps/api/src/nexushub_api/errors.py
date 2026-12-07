"""Typed API errors with a single JSON error envelope.

Every error the API returns has the same shape::

    {"error": {"code": "not_found", "message": "..."}}

Clients only ever need to read ``error.code``; humans read the message.
Every failure class is funnelled through it — including validation errors
and unexpected exceptions — so clients parse one envelope, not one per
framework quirk. With ``NEXUS_DEBUG=true`` the 500 envelope also carries
the exception text, which keeps development honest without leaking
internals in production.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from nexusagent import ConfigurationError, NexusAgentError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Base class for errors that map onto a deliberate HTTP response."""

    status_code: int = 400
    code: str = "invalid_request"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        self.headers = headers or {}


class NotFoundError(ApiError):
    status_code = 404
    code = "not_found"


class ConflictError(ApiError):
    status_code = 409
    code = "conflict"


class UnauthorizedError(ApiError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(ApiError):
    status_code = 403
    code = "forbidden"


class RateLimitedError(ApiError):
    status_code = 429
    code = "rate_limited"


class UpstreamError(ApiError):
    status_code = 502
    code = "upstream_error"


def _envelope(code: str, message: str, request: Request | None = None) -> dict[str, dict[str, str]]:
    error = {"code": code, "message": message}
    request_id = getattr(request.state, "request_id", None) if request is not None else None
    if request_id:
        # Lets an operator find the matching access-log line for a report.
        error["request_id"] = request_id
    return {"error": error}


def _describe_validation_error(exc: RequestValidationError) -> str:
    parts = []
    for error in exc.errors():
        if error.get("type") == "json_invalid":
            parts.append("body: request body is not valid JSON")
            continue
        loc = ".".join(str(item) for item in error.get("loc", ()) if item != "body")
        parts.append(f"{loc or 'request'}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts)


#: Error codes for HTTP errors raised by the framework itself (unknown
#: routes, wrong methods, oversized bodies, unparsable requests).
_HTTP_ERROR_CODES = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "rate_limited",
}


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the error envelope handlers to ``app``."""

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope(exc.code, str(exc), request),
            headers=exc.headers or None,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Framework-raised errors (404 for unknown routes, 405, 413, ...)
        # would otherwise answer FastAPI's bare {"detail": ...} shape.
        code = _HTTP_ERROR_CODES.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ")
        return JSONResponse(
            status_code=exc.status_code,
            content=_envelope(code, message.lower(), request),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # FastAPI's default 422 body is a bare ``detail`` list; route it
        # through the envelope like every other failure.
        return JSONResponse(
            status_code=422,
            content=_envelope("validation_error", _describe_validation_error(exc), request),
        )

    @app.exception_handler(ConfigurationError)
    async def handle_configuration_error(request: Request, exc: ConfigurationError) -> JSONResponse:
        # A bad provider name or model setting is a deployment problem, not
        # something the caller can fix — answer 500, not 4xx.
        return JSONResponse(status_code=500, content=_envelope("config_error", str(exc), request))

    @app.exception_handler(NexusAgentError)
    async def handle_engine_error(request: Request, exc: NexusAgentError) -> JSONResponse:
        return JSONResponse(status_code=502, content=_envelope("upstream_error", str(exc), request))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        settings = getattr(request.app.state, "settings", None)
        debug = bool(settings and settings.debug)
        message = f"{type(exc).__name__}: {exc}" if debug else "internal server error"
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        # Starlette answers unhandled exceptions from ServerErrorMiddleware,
        # outside every user middleware, so the request-id header has to be
        # set here explicitly.
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=500,
            content=_envelope("internal_error", message, request),
            headers={"X-Request-ID": request_id} if request_id else None,
        )
