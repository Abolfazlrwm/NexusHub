"""Process logging for ``nexushub-api serve``.

``NEXUS_LOG_FORMAT=json`` emits one JSON object per line — ready for Loki,
Elasticsearch or any log pipeline — with request fields (``request_id``,
``method``, ``path``, ``status``, ``duration_ms``) as top-level keys on
access-log lines. ``text`` (the default) keeps human-readable lines.

The application itself never configures logging on import or in
``create_app``: embedding or testing the app leaves the host's logging
alone. Only the CLI ``serve`` command applies this configuration.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

#: Extra attributes promoted to top-level JSON keys when present.
CONTEXT_FIELDS = ("request_id", "method", "path", "status", "duration_ms")


class JsonFormatter(logging.Formatter):
    """Render a log record as a single-line JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def build_log_config(log_format: str = "text", level: str = "INFO") -> dict[str, Any]:
    """A ``logging.config.dictConfig`` mapping for the gateway and uvicorn."""
    formatter = "json" if log_format == "json" else "text"
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "text": {"format": "%(asctime)s %(levelname)-7s %(name)s: %(message)s"},
            "json": {"()": f"{__name__}.JsonFormatter"},
        },
        "handlers": {
            "stderr": {
                "class": "logging.StreamHandler",
                "formatter": formatter,
                "stream": "ext://sys.stderr",
            }
        },
        "root": {"handlers": ["stderr"], "level": level},
        "loggers": {
            # uvicorn's own loggers go through the same handler and format.
            "uvicorn": {"handlers": [], "level": level, "propagate": True},
            "uvicorn.error": {"handlers": [], "level": level, "propagate": True},
            # The gateway writes its own, richer access log
            # (nexushub_api.access); uvicorn's would duplicate every line.
            "uvicorn.access": {"handlers": [], "level": "WARNING", "propagate": False},
        },
    }
