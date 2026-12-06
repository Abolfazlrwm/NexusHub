"""Retry policy of the OpenAI-compatible provider."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from nexusagent.exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from nexusagent.providers import OpenAICompatProvider, openai_compat
from nexusagent.types import Message

BASE_URL = "https://provider.test/v1"


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """Record backoff delays instead of waiting them out."""
    recorded: list[float] = []

    async def fake_sleep(delay: float) -> None:
        recorded.append(delay)

    monkeypatch.setattr(openai_compat, "_sleep", fake_sleep)
    return recorded


def ok_body(content: str = "done") -> dict[str, Any]:
    return {
        "model": "m",
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def scripted(responses: list[Any]):
    """A transport that replays responses (or raises exceptions) in order."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    return client, calls


def provider(client, **kwargs) -> OpenAICompatProvider:
    return OpenAICompatProvider(model="m", http_client=client, **kwargs)


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
async def test_transient_statuses_are_retried(sleeps, status):
    client, calls = scripted(
        [httpx.Response(status, text="busy"), httpx.Response(200, json=ok_body())]
    )
    async with client:
        result = await provider(client).complete([Message.user("hi")])
    assert result.content == "done"
    assert len(calls) == 2
    assert len(sleeps) == 1


async def test_connection_errors_and_timeouts_are_retried(sleeps):
    client, calls = scripted(
        [
            httpx.ConnectError("refused"),
            httpx.ReadTimeout("slow"),
            httpx.Response(200, json=ok_body()),
        ]
    )
    async with client:
        result = await provider(client).complete([Message.user("hi")])
    assert result.content == "done"
    assert len(calls) == 3


async def test_gives_up_after_max_retries(sleeps):
    client, calls = scripted([httpx.Response(503, text="down")])
    async with client:
        with pytest.raises(ProviderError, match="HTTP 503") as excinfo:
            await provider(client, max_retries=3).complete([Message.user("hi")])
    assert excinfo.value.status_code == 503
    assert len(calls) == 4
    assert len(sleeps) == 3


async def test_timeout_surfaces_as_timeout_error_after_retries(sleeps):
    client, _ = scripted([httpx.ReadTimeout("slow")])
    async with client:
        with pytest.raises(ProviderTimeoutError) as excinfo:
            await provider(client, max_retries=1).complete([Message.user("hi")])
    assert isinstance(excinfo.value.__cause__, httpx.ReadTimeout)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
async def test_client_errors_are_not_retried(sleeps, status):
    client, calls = scripted([httpx.Response(status, text="no")])
    async with client:
        with pytest.raises(ProviderError):
            await provider(client).complete([Message.user("hi")])
    assert len(calls) == 1
    assert sleeps == []


async def test_auth_errors_are_never_retried(sleeps):
    client, calls = scripted([httpx.Response(401, text="bad key")])
    async with client:
        with pytest.raises(ProviderAuthError):
            await provider(client, max_retries=5).complete([Message.user("hi")])
    assert len(calls) == 1


async def test_retry_after_is_honoured(sleeps):
    client, _ = scripted(
        [
            httpx.Response(429, text="slow", headers={"retry-after": "3"}),
            httpx.Response(200, json=ok_body()),
        ]
    )
    async with client:
        await provider(client).complete([Message.user("hi")])
    assert sleeps == [3.0]


async def test_retry_after_beyond_ceiling_fails_fast(sleeps):
    client, calls = scripted([httpx.Response(429, text="slow", headers={"retry-after": "120"})])
    async with client:
        with pytest.raises(ProviderRateLimitError):
            await provider(client, retry_max_delay=20).complete([Message.user("hi")])
    assert len(calls) == 1
    assert sleeps == []


async def test_backoff_grows_and_stays_bounded(sleeps):
    client, _ = scripted([httpx.Response(500, text="x")])
    async with client:
        with pytest.raises(ProviderError):
            await provider(
                client, max_retries=6, retry_base_delay=1.0, retry_max_delay=8.0
            ).complete([Message.user("hi")])
    ceilings = [1, 2, 4, 8, 8, 8]
    assert len(sleeps) == len(ceilings)
    for delay, ceiling in zip(sleeps, ceilings, strict=True):
        assert ceiling / 2 <= delay <= ceiling


async def test_max_retries_zero_disables_retries(sleeps):
    client, calls = scripted([httpx.Response(503, text="down")])
    async with client:
        with pytest.raises(ProviderError):
            await provider(client, max_retries=0).complete([Message.user("hi")])
    assert len(calls) == 1


async def test_stream_retries_before_the_first_byte(sleeps):
    body = "".join(
        f"data: {json.dumps(chunk)}\n\n"
        for chunk in [
            {"model": "m", "choices": [{"delta": {"content": "hel"}}]},
            {"model": "m", "choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]},
        ]
    ) + "data: [DONE]\n\n"
    client, calls = scripted(
        [httpx.Response(502, text="gateway"), httpx.Response(200, text=body)]
    )
    async with client:
        events = [event async for event in provider(client).stream([Message.user("hi")])]
    deltas = [event.delta for event in events if event.type == "text_delta"]
    assert deltas == ["hel", "lo"]  # exactly once each
    assert len(calls) == 2


async def test_mid_stream_failures_are_not_retried(sleeps):
    async def broken():
        yield b'data: {"choices": [{"delta": {"content": "partial"}}]}\n\n'
        raise httpx.ReadError("connection reset")

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=broken())

    calls: list[httpx.Request] = []
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url=BASE_URL
    ) as client:
        with pytest.raises(ProviderError, match="mid-response"):
            async for _ in provider(client).stream([Message.user("hi")]):
                pass
    assert len(calls) == 1
    assert sleeps == []


def test_invalid_retry_settings_rejected():
    with pytest.raises(ValueError):
        OpenAICompatProvider(model="m", max_retries=-1)
    with pytest.raises(ValueError):
        OpenAICompatProvider(model="m", retry_base_delay=-0.1)
