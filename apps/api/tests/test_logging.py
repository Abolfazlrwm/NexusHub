"""Structured logging configuration used by `nexushub-api serve`."""

from __future__ import annotations

import io
import json
import logging
import logging.config

import pytest

from nexushub_api import cli
from nexushub_api.logging_config import JsonFormatter, build_log_config
from nexushub_api.settings import Settings


def _record(**extra):
    record = logging.LogRecord(
        "nexushub_api.access", logging.INFO, __file__, 1, "GET %s", ("/x",), None
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_emits_one_object_with_context_fields():
    line = JsonFormatter().format(
        _record(request_id="abc", method="GET", path="/x", status=200, duration_ms=1.5)
    )
    payload = json.loads(line)
    assert payload["message"] == "GET /x"
    assert payload["level"] == "info"
    assert payload["logger"] == "nexushub_api.access"
    assert payload["request_id"] == "abc"
    assert payload["status"] == 200
    assert payload["ts"].endswith("+00:00")
    assert "\n" not in line


def test_json_formatter_includes_tracebacks():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exc_info"]


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_log_config_is_valid_and_silences_uvicorn_access(fmt):
    config = build_log_config(fmt, "WARNING")
    stream = io.StringIO()
    config["handlers"]["stderr"]["stream"] = stream
    try:
        logging.config.dictConfig(config)
        logging.getLogger("nexushub_api.test").warning("hello %s", "world")
        logging.getLogger("uvicorn.access").warning("duplicate line")
        output = stream.getvalue()
    finally:
        logging.config.dictConfig({"version": 1, "disable_existing_loggers": False})
        logging.getLogger().handlers.clear()
    assert "hello world" in output
    assert "duplicate line" not in output
    if fmt == "json":
        assert json.loads(output.splitlines()[0])["message"] == "hello world"


def test_access_log_carries_structured_fields(client, caplog):
    with caplog.at_level(logging.INFO, logger="nexushub_api.access"):
        response = client.get("/healthz", headers={"X-Request-ID": "trace-1"})
    record = next(r for r in caplog.records if r.name == "nexushub_api.access")
    assert record.request_id == "trace-1" == response.headers["x-request-id"]
    assert (record.method, record.path, record.status) == ("GET", "/healthz", 200)
    assert record.duration_ms >= 0


def test_serve_applies_log_settings(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: captured.update(kwargs))
    monkeypatch.setenv("NEXUS_LOG_FORMAT", "json")
    monkeypatch.setenv("NEXUS_LOG_LEVEL", "debug")
    assert cli.main(["--database-url", f"sqlite:///{tmp_path}/s.db", "serve", "--port", "9"]) == 0
    assert captured["port"] == 9
    assert captured["access_log"] is False
    assert captured["log_config"]["handlers"]["stderr"]["formatter"] == "json"
    assert captured["log_config"]["root"]["level"] == "DEBUG"


def test_log_level_is_case_insensitive():
    assert Settings(log_level="warning", _env_file=None).log_level == "WARNING"
