"""Wall-clock run budget (AgentConfig.max_run_seconds)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, ClassVar

import pytest
from pydantic import ValidationError

from engine_fakes import FakeProvider, text_result, tool_result
from nexusagent import Agent, AgentConfig, RunTimeoutError, Tool, ToolRegistry
from nexusagent.providers.base import ProviderEvent
from nexusagent.types import Role, ToolCall


class SlowStreamProvider(FakeProvider):
    """Streams the first delta, then stalls far beyond any budget."""

    def __init__(self) -> None:
        super().__init__([])
        self.closed = False

    async def stream(self, messages, tools=None, **overrides):
        try:
            yield ProviderEvent(type="text_delta", delta="thinking")
            await asyncio.sleep(30)
            yield ProviderEvent(type="text_delta", delta="never")
        finally:
            self.closed = True


class SlowTool(Tool):
    name = "slow"
    description = "Takes far too long."
    parameters: ClassVar[dict[str, Any]] = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> str:
        await asyncio.sleep(30)
        return "done"  # pragma: no cover


async def test_stalled_provider_hits_the_budget_quickly():
    provider = SlowStreamProvider()
    agent = Agent(provider=provider, config=AgentConfig(max_run_seconds=0.2))
    started = time.perf_counter()
    deltas = []
    with pytest.raises(RunTimeoutError, match="time budget"):
        async for event in agent.run_stream("hi"):
            if event.type == "text_delta":
                deltas.append(event.delta)
    assert time.perf_counter() - started < 2
    assert deltas == ["thinking"]
    assert provider.closed  # the provider stream was closed, not leaked


async def test_slow_tool_hits_the_budget_and_history_stays_consistent():
    tools = ToolRegistry()
    tools.register(SlowTool())
    call = ToolCall(id="c1", name="slow", arguments={})
    agent = Agent(
        provider=FakeProvider([tool_result([call])]),
        config=AgentConfig(max_run_seconds=0.2),
        tools=tools,
    )
    with pytest.raises(RunTimeoutError):
        await agent.run("go")
    history = await agent.memory.messages()
    assert history[-2].role is Role.ASSISTANT and history[-2].tool_calls
    assert history[-1].role is Role.TOOL
    assert history[-1].tool_call_id == "c1"
    assert "time budget" in (history[-1].content or "")


async def test_runs_within_budget_are_unaffected():
    agent = Agent(
        provider=FakeProvider([text_result("quick answer")]),
        config=AgentConfig(max_run_seconds=5),
    )
    result = await agent.run("hi")
    assert result.output == "quick answer"


async def test_an_exhausted_budget_fails_before_calling_the_provider():
    from nexusagent.agents.agent import _within

    async def never_awaited() -> str:  # pragma: no cover - must not run
        return "x"

    with pytest.raises(RunTimeoutError):
        await _within(never_awaited(), time.perf_counter() - 1)


@pytest.mark.parametrize("value", [0, -1])
def test_budget_must_be_positive(value):
    with pytest.raises(ValidationError):
        AgentConfig(max_run_seconds=value)
