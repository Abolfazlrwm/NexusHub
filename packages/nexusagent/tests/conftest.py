"""Shared fixtures for engine tests (test doubles live in engine_fakes.py)."""

from __future__ import annotations

import pytest

from nexusagent.tools import ToolRegistry, register_builtin_tools


@pytest.fixture
def builtin_registry() -> ToolRegistry:
    return register_builtin_tools(ToolRegistry())
