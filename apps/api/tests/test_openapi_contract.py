"""The committed OpenAPI snapshot matches the code."""

from __future__ import annotations

from pathlib import Path

import pytest

from nexushub_api.cli import main
from nexushub_api.main import create_app
from nexushub_api.openapi import render_openapi
from nexushub_api.settings import Settings

SNAPSHOT = Path(__file__).resolve().parents[3] / "docs-site" / "openapi.json"


@pytest.mark.skipif(not SNAPSHOT.exists(), reason="snapshot only exists in the repository")
def test_openapi_snapshot_is_current(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/o.db", _env_file=None)
    current = render_openapi(create_app(settings))
    assert current == SNAPSHOT.read_text(encoding="utf-8"), (
        "the API contract changed: run `make openapi` and commit docs-site/openapi.json"
    )


def test_cli_writes_the_schema(tmp_path):
    target = tmp_path / "schema.json"
    exit_code = main(["--database-url", f"sqlite:///{tmp_path}/c.db", "openapi", "-o", str(target)])
    assert exit_code == 0
    text = target.read_text(encoding="utf-8")
    assert '"/v1/agents"' in text
    assert '"/metrics"' not in text
