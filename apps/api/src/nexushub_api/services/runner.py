"""The bridge between HTTP resources and the nexusagent runtime.

The gateway never re-implements agent behaviour: it stores configuration,
builds engine objects per run, and records what happened back to SQL.

One deliberate choice: DB-backed sessions run with unlimited in-run memory
(``max_messages=None``). The database is the source of truth for history —
trimming already happened before stored messages were written — so the
gateway replays the full transcript and lets the engine append to it.
"""

from __future__ import annotations

import contextlib
import logging
import os
from typing import Any

from nexusagent import (
    DEFAULT_BASE_URL,
    Agent,
    AgentConfig,
    AgentRunResult,
    ConfigurationError,
    InMemoryMemory,
    Role,
    ToolCall,
    ToolRegistry,
    register_builtin_tools,
)
from nexusagent import (
    Message as EngineMessage,
)
from sqlmodel import Session

from .. import crud
from ..deps import ProviderFactory
from ..models import Agent as AgentRow
from ..models import ChatSession
from ..models import Message as StoredMessage

logger = logging.getLogger(__name__)


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def provider_kwargs(agent_row: AgentRow) -> dict[str, Any]:
    """Resolve provider construction settings for a stored agent.

    Explicit ``provider_config`` wins over environment variables
    (``OPENAI_API_KEY``, ``OPENAI_BASE_URL``) so operators can keep secrets
    out of the database while still configuring agents per deployment.
    ``timeout`` (seconds), ``max_retries`` and ``default_headers`` are
    forwarded to the provider client when present.

    The operator's ``OPENAI_API_KEY`` is only ever sent to the endpoint it
    belongs to: the environment's ``OPENAI_BASE_URL`` (or the engine default
    when that is unset). An agent that points ``base_url`` somewhere else
    must carry its own ``api_key`` — otherwise any API caller could
    exfiltrate the operator's provider credential to a host they control.
    """
    cfg = dict(agent_row.provider_config or {})
    kwargs: dict[str, Any] = {"model": agent_row.model}
    configured_base_url = cfg.get("base_url") or os.getenv("OPENAI_BASE_URL")
    if configured_base_url:
        kwargs["base_url"] = configured_base_url
    env_base_url = os.getenv("OPENAI_BASE_URL") or DEFAULT_BASE_URL
    effective_base_url = configured_base_url or DEFAULT_BASE_URL
    api_key = cfg.get("api_key")
    if not api_key and _normalize_url(effective_base_url) == _normalize_url(env_base_url):
        api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        kwargs["api_key"] = api_key
    timeout = cfg.get("timeout")
    if timeout:
        kwargs["timeout"] = float(timeout)
    if cfg.get("max_retries") is not None:
        kwargs["max_retries"] = int(cfg["max_retries"])
    headers = cfg.get("default_headers")
    if headers:
        kwargs["default_headers"] = {str(k): str(v) for k, v in dict(headers).items()}
    return kwargs


def build_engine_agent(
    agent_row: AgentRow,
    provider_factory: ProviderFactory,
    *,
    max_run_seconds: float | None = None,
) -> Agent:
    """Materialise a stored agent as an engine ``Agent`` ready to run.

    ``max_run_seconds`` bounds the whole run (model and tool calls); the
    engine raises ``RunTimeoutError`` past it, which the routes record as a
    failed run.
    """
    config = AgentConfig(
        model=agent_row.model,
        system_prompt=agent_row.system_prompt or None,
        temperature=agent_row.temperature,
        max_iterations=agent_row.max_iterations,
        max_run_seconds=max_run_seconds or None,
    )
    try:
        provider = provider_factory(agent_row.provider, **provider_kwargs(agent_row))
    except (TypeError, ValueError) as exc:
        # Rows written before provider_config validation existed can still
        # hold unusable values; fail the run cleanly instead of crashing.
        # The raw Python error goes to the server log, not to the client.
        logger.warning(
            "agent %s has an unusable provider configuration: %s", agent_row.id, exc
        )
        raise ConfigurationError(
            f"invalid provider configuration ({type(exc).__name__}); "
            "check the agent's provider_config"
        ) from exc
    tools = register_builtin_tools(ToolRegistry())
    return Agent(provider=provider, config=config, tools=tools, memory=InMemoryMemory())


def stored_to_engine(stored: list[StoredMessage]) -> list[EngineMessage]:
    """Replay stored message rows as engine messages."""
    messages: list[EngineMessage] = []
    for row in stored:
        tool_calls = [ToolCall.model_validate(call) for call in (row.tool_calls or [])]
        messages.append(
            EngineMessage(
                role=Role(row.role),
                content=row.content,
                tool_calls=tool_calls,
                tool_call_id=row.tool_call_id,
                name=row.name,
            )
        )
    return messages


def prepare_agent_run(
    session: Session,
    *,
    agent_row: AgentRow,
    chat_session: ChatSession | None,
    provider_factory: ProviderFactory,
    max_run_seconds: float | None = None,
) -> tuple[Agent, list[EngineMessage]]:
    """Build the engine agent and seed it with the session's history.

    Returns the agent plus the replayed prior messages; callers need the
    prior list to slice off the messages a run appends.
    """
    engine_agent = build_engine_agent(
        agent_row, provider_factory, max_run_seconds=max_run_seconds
    )
    prior: list[EngineMessage] = []
    if chat_session is not None:
        prior = stored_to_engine(crud.list_messages(session, chat_session.id))
    return engine_agent, prior


async def close_provider(engine_agent: Agent) -> None:
    """Release the provider's HTTP client after a run.

    Providers are built per run, and the OpenAI-compatible one owns an
    ``httpx.AsyncClient``; without this every run leaked a connection pool.
    """
    aclose = getattr(engine_agent.provider, "aclose", None)
    if aclose is not None:
        with contextlib.suppress(Exception):
            await aclose()


async def seed_memory(engine_agent: Agent, prior: list[EngineMessage]) -> None:
    """Replay prior conversation turns into the agent's memory."""
    for message in prior:
        await engine_agent.memory.add(message)


def persist_new_messages(
    session: Session,
    chat_session_id: str,
    *,
    full: list[EngineMessage],
    prior: list[EngineMessage],
    has_system_prompt: bool,
) -> list[StoredMessage]:
    """Store the messages a run appended to the conversation.

    The engine seeds ``[system?]`` before the replayed prior messages, so
    the full in-memory history is ``[system?] + prior + exchange``. The
    system message is transient (re-seeded every run, never stored); the
    stored transcript gains everything after it.
    """
    offset = (1 if has_system_prompt else 0) + len(prior)
    if len(full) <= offset:
        # Nothing new (or the in-memory history shrank below the replayed
        # transcript) — persist nothing rather than guess at a slice.
        return []
    rows: list[StoredMessage] = []
    for message in full[offset:]:
        rows.append(
            crud.add_message(
                session,
                chat_session_id,
                role=message.role.value,
                content=message.content,
                tool_calls=[call.model_dump() for call in message.tool_calls] or None,
                tool_call_id=message.tool_call_id,
                name=message.name,
            )
        )
    return rows


async def execute_run(
    session: Session,
    *,
    agent_row: AgentRow,
    text: str,
    chat_session: ChatSession | None,
    provider_factory: ProviderFactory,
    max_run_seconds: float | None = None,
) -> tuple[AgentRunResult, list[EngineMessage]]:
    """Run an agent to completion, replaying stored history first."""
    engine_agent, prior = prepare_agent_run(
        session,
        agent_row=agent_row,
        chat_session=chat_session,
        provider_factory=provider_factory,
        max_run_seconds=max_run_seconds,
    )
    try:
        await seed_memory(engine_agent, prior)
        result = await engine_agent.run(text)
    finally:
        await close_provider(engine_agent)
    return result, prior
