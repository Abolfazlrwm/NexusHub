"""OpenAI-compatible chat-completions provider.

One wire format covers OpenAI, OpenRouter, Together, Groq, vLLM, LM Studio
and Ollama (through its OpenAI shim) — exactly the endpoints a self-hosted
deployment wants. Point ``base_url`` at any of them and the rest of the
runtime does not care which one answered.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from ..types import FinishReason, Message, ToolCall, Usage
from .base import ChatResult, ProviderEvent

DEFAULT_BASE_URL = "https://api.openai.com/v1"
_USER_AGENT = "nexusagent (github.com/Abolfazlrwm/NexusHub)"

#: HTTP statuses worth retrying: the request may succeed unchanged later.
RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

# Indirection so tests can make backoff instantaneous.
_sleep = asyncio.sleep

_FINISH_REASONS = {
    "stop": FinishReason.STOP,
    "tool_calls": FinishReason.TOOL_CALLS,
    "length": FinishReason.LENGTH,
}


def _map_finish_reason(raw: str | None) -> FinishReason:
    return _FINISH_REASONS.get(raw or "", FinishReason.STOP)


def _parse_usage(raw: dict[str, Any] | None) -> Usage:
    if not raw:
        return Usage()
    return Usage(
        prompt_tokens=int(raw.get("prompt_tokens") or 0),
        completion_tokens=int(raw.get("completion_tokens") or 0),
    )


class OpenAICompatProvider:
    """Chat provider for any OpenAI-compatible ``/chat/completions`` endpoint.

    Pass ``http_client`` to inject a pre-configured :class:`httpx.AsyncClient`
    (handy for tests and shared connection pools). An injected client is
    owned by the caller and never closed by the provider; one the provider
    creates itself is closed by :meth:`aclose`.

    Transient failures — timeouts, dropped connections and HTTP 408, 429,
    500, 502, 503, 504 — are retried up to ``max_retries`` times with
    exponential backoff and jitter. A numeric ``Retry-After`` header is
    honoured; when it asks for longer than ``retry_max_delay`` the error is
    raised at once rather than retried too early. Authentication and
    request errors are never retried, and a stream is only retried before
    its first byte arrives, so callers never receive duplicated deltas.
    """

    name = "openai"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 120.0,
        default_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 20.0,
    ) -> None:
        if not model:
            raise ValueError("model must be a non-empty string")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if retry_base_delay < 0 or retry_max_delay < 0:
            raise ValueError("retry delays must be >= 0")
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._api_key = api_key
        self._default_headers = dict(default_headers or {})
        self._client = http_client
        # An injected client belongs to the caller; only clients this
        # provider created itself are closed by aclose().
        self._owns_client = http_client is None

    async def aclose(self) -> None:
        """Close the client this provider owns, if it created one."""
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> OpenAICompatProvider:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    # -- public API ------------------------------------------------------------

    async def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **overrides: Any,
    ) -> ChatResult:
        """Perform a non-streaming chat completion."""
        payload = self._build_payload(messages, tools, overrides, stream=False)
        response = await self._request(payload)
        return self._parse_response(response)

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **overrides: Any,
    ) -> AsyncIterator[ProviderEvent]:
        """Stream a chat completion as provider events.

        Yields ``text_delta`` events as content arrives, then a single
        ``done`` event carrying the assembled result.
        """
        payload = self._build_payload(messages, tools, overrides, stream=True)
        # Ask for usage data, but leave room for callers who disable it —
        # some older OpenAI-compatible servers reject the field outright.
        payload.setdefault("stream_options", {"include_usage": True})

        response = await self._send(payload, stream=True)
        try:
            try:
                async for event in self._parse_stream(response):
                    yield event
            except httpx.HTTPError as exc:
                # Disconnects and read errors mid-stream used to escape as
                # raw httpx exceptions; map them like any other failure.
                raise ProviderError(f"provider stream failed mid-response: {exc}") from exc
        finally:
            await response.aclose()

    # -- internals -----------------------------------------------------------

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
            )
        return self._client

    def _headers(self) -> dict[str, str]:
        """Per-request headers.

        Auth is attached per request rather than baked into the client so
        that injected clients (tests, platform connection pools) send the
        same credentials as provider-owned ones.
        """
        headers = {
            "User-Agent": _USER_AGENT,
            **self._default_headers,
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _build_payload(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        overrides: dict[str, Any],
        *,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [message.to_openai() for message in messages],
            **overrides,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        return payload

    async def _request(self, payload: dict[str, Any]) -> httpx.Response:
        return await self._send(payload, stream=False)

    async def _send(self, payload: dict[str, Any], *, stream: bool) -> httpx.Response:
        """POST ``payload``, retrying transient failures; return a 2xx/3xx response.

        With ``stream=True`` the returned response body is still unread and
        the caller must close it.
        """
        client = self._ensure_client()
        attempt = 0
        while True:
            request = client.build_request(
                "POST", "/chat/completions", json=payload, headers=self._headers()
            )
            error: ProviderError
            try:
                response = await client.send(request, stream=stream)
            except httpx.TimeoutException as exc:
                error = ProviderTimeoutError(f"provider timed out after {self.timeout}s")
                error.__cause__ = exc
            except httpx.HTTPError as exc:
                error = ProviderError(f"connection to provider failed: {exc}")
                error.__cause__ = exc
            else:
                if response.status_code < 400:
                    return response
                try:
                    await self._raise_for_status(response)
                except ProviderError as exc:
                    error = exc
                finally:
                    await response.aclose()

            delay = self._retry_delay(error, attempt)
            if delay is None:
                raise error
            await _sleep(delay)
            attempt += 1

    def _retry_delay(self, error: ProviderError, attempt: int) -> float | None:
        """Seconds to wait before retrying ``error``, or ``None`` to give up."""
        if attempt >= self.max_retries or isinstance(error, ProviderAuthError):
            return None
        transient = isinstance(error, ProviderTimeoutError) or (
            error.status_code is None or error.status_code in RETRYABLE_STATUSES
        )
        if not transient:
            return None
        if isinstance(error, ProviderRateLimitError):
            requested = error.retry_after_seconds
            if requested is not None:
                # Retrying before the server's deadline only burns quota.
                return requested if requested <= self.retry_max_delay else None
        ceiling = min(self.retry_max_delay, self.retry_base_delay * (2**attempt))
        # "Equal jitter": at least half the backoff, spread to avoid herds.
        return ceiling / 2 + random.uniform(0, ceiling / 2)

    async def _raise_for_status(self, response: httpx.Response) -> None:
        body = (await response.aread()).decode("utf-8", errors="replace")
        status = response.status_code
        snippet = body[:2000]
        if status in (401, 403):
            raise ProviderAuthError(
                "provider rejected the API key",
                status_code=status,
                response_body=snippet,
            )
        if status == 429:
            raise ProviderRateLimitError(
                "provider rate limit exceeded",
                status_code=status,
                response_body=snippet,
                retry_after=response.headers.get("retry-after"),
            )
        raise ProviderError(
            f"provider returned HTTP {status}",
            status_code=status,
            response_body=snippet,
        )

    def _parse_response(self, response: httpx.Response) -> ChatResult:
        data = response.json()
        choices = data.get("choices") or [{}]
        message = choices[0].get("message") or {}
        tool_calls = message.get("tool_calls") or []
        return ChatResult(
            content=message.get("content"),
            tool_calls=[ToolCall.from_openai(call) for call in tool_calls],
            usage=_parse_usage(data.get("usage")),
            finish_reason=_map_finish_reason(choices[0].get("finish_reason")),
            model=data.get("model", self.model),
        )

    async def _parse_stream(self, response: httpx.Response) -> AsyncIterator[ProviderEvent]:
        text_parts: list[str] = []
        tool_calls: dict[int, dict[str, str]] = {}
        finish_reason: str | None = None
        usage = Usage()
        model = self.model

        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line.removeprefix("data:").strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue

            model = chunk.get("model") or model
            usage_chunk = chunk.get("usage")
            if usage_chunk is not None:
                # Most providers send a dedicated usage-only chunk at the end
                # (when include_usage is on); some attach usage to the final
                # choices chunk instead. Both are handled here, and a chunk
                # without usage never resets what we have already counted.
                usage = _parse_usage(usage_chunk)
            choices = chunk.get("choices") or []
            if not choices:
                continue

            choice = choices[0]
            finish_reason = choice.get("finish_reason") or finish_reason
            delta = choice.get("delta") or {}

            content_delta = delta.get("content")
            if content_delta:  # falsy deltas (None or "") add nothing to append
                text_parts.append(content_delta)
                yield ProviderEvent(type="text_delta", delta=content_delta)

            for tool_delta in delta.get("tool_calls") or []:
                index = tool_delta.get("index", 0)
                accumulator = tool_calls.setdefault(
                    index, {"id": "", "name": "", "arguments": ""}
                )
                if tool_delta.get("id"):
                    accumulator["id"] = tool_delta["id"]
                function = tool_delta.get("function") or {}
                if function.get("name"):
                    accumulator["name"] = function["name"]
                if function.get("arguments"):
                    accumulator["arguments"] += function["arguments"]

        yield ProviderEvent(
            type="done",
            result=ChatResult(
                content="".join(text_parts) or None,
                tool_calls=[
                    ToolCall.from_openai(
                        {
                            "id": acc["id"],
                            "type": "function",
                            "function": {
                                "name": acc["name"],
                                "arguments": acc["arguments"],
                            },
                        }
                    )
                    for _, acc in sorted(tool_calls.items())
                ],
                usage=usage,
                finish_reason=_map_finish_reason(finish_reason),
                model=model,
            ),
        )
