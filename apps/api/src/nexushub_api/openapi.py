"""Deterministic rendering of the gateway's OpenAPI document.

The rendered schema is committed as ``docs-site/openapi.json``: API
contract changes show up as reviewable diffs, the docs site serves the
file, and a test fails when code and snapshot drift apart. Regenerate it
with ``make openapi`` (``nexushub-api openapi -o docs-site/openapi.json``).
"""

from __future__ import annotations

import json

from fastapi import FastAPI


def render_openapi(app: FastAPI) -> str:
    """The app's OpenAPI document as stable, sorted, pretty-printed JSON."""
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
