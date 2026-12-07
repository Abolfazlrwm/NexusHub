"""Test doubles shared by the gateway tests.

Kept out of ``conftest.py`` under a unique module name: both packages have
a ``conftest``, and importing doubles from an ambiguous module name made
static analysis (CodeQL) resolve calls against the wrong class.
"""

from __future__ import annotations

from nexusagent import ChatResult, ProviderEvent, Usage
from nexusagent.providers.base import ChatProvider


class FakeProvider(ChatProvider):
    """Deterministic provider for tests: echoes a fixed answer."""

    name = "fake"

    def __init__(self, *, model: str = "fake-mini", **kwargs: object) -> None:
        self.model = model

    async def complete(self, messages, tools=None, **overrides):
        return ChatResult(
            content="fake says hi",
            usage=Usage(prompt_tokens=2, completion_tokens=3),
            model=self.model,
        )

    async def stream(self, messages, tools=None, **overrides):
        yield ProviderEvent(type="text_delta", delta="fake ")
        yield ProviderEvent(type="text_delta", delta="says hi")
        yield ProviderEvent(
            type="done",
            result=ChatResult(
                content="fake says hi",
                usage=Usage(prompt_tokens=2, completion_tokens=3),
                model=self.model,
            ),
        )
