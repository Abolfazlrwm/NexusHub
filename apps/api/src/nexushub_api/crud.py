"""CRUD helpers.

Routers stay thin; every database interaction lives here so the query
patterns are reviewable in one place. Each helper takes an active
``Session`` and never commits — transactions belong to the callers.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, delete
from sqlmodel import Session, col, func, select

from .models import Agent, ApiKey, ChatSession, Message, Run, new_id, utcnow
from .provider_config import restore_masked
from .schemas import AgentCreate, AgentUpdate, SessionCreate

# -- agents ---------------------------------------------------------------------


def create_agent(session: Session, data: AgentCreate) -> Agent:
    agent = Agent(**data.model_dump())
    session.add(agent)
    session.flush()
    return agent


def get_agent(session: Session, agent_id: str) -> Agent | None:
    return session.get(Agent, agent_id)


def get_agent_by_name(session: Session, name: str) -> Agent | None:
    return session.exec(select(Agent).where(Agent.name == name)).first()


def list_agents(session: Session, limit: int, offset: int) -> tuple[list[Agent], int]:
    total = session.exec(select(func.count()).select_from(Agent)).one()
    query = select(Agent).order_by(col(Agent.created_at)).offset(offset).limit(limit)
    items = list(session.exec(query))
    return items, int(total)


def update_agent(session: Session, agent: Agent, data: AgentUpdate) -> Agent:
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "provider_config":
            # A read-modify-write client echoes the masked secrets back;
            # keep the stored values instead of storing the masks.
            value = restore_masked(value or {}, agent.provider_config)
        setattr(agent, field, value)
    agent.updated_at = utcnow()
    session.add(agent)
    session.flush()
    return agent


def delete_agent(session: Session, agent: Agent) -> None:
    """Remove an agent together with its sessions, messages and runs.

    Set-based deletes: a constant number of statements regardless of how
    many messages and runs the agent accumulated (the previous per-row
    ORM deletes loaded every message into memory first).
    """
    agent_sessions = select(ChatSession.id).where(ChatSession.agent_id == agent.id)
    session.execute(delete(Run).where(col(Run.agent_id) == agent.id))
    session.execute(delete(Message).where(col(Message.session_id).in_(agent_sessions)))
    session.execute(delete(ChatSession).where(col(ChatSession.agent_id) == agent.id))
    session.delete(agent)


# -- api keys -------------------------------------------------------------------


def create_api_key(session: Session, *, name: str, key_hash: str, prefix: str) -> ApiKey:
    key = ApiKey(name=name, key_hash=key_hash, prefix=prefix)
    session.add(key)
    session.flush()
    return key


def get_api_key(session: Session, key_id: str) -> ApiKey | None:
    return session.get(ApiKey, key_id)


def find_api_key_by_hash(session: Session, key_hash: str) -> ApiKey | None:
    return session.exec(select(ApiKey).where(ApiKey.key_hash == key_hash)).first()


def count_api_keys(session: Session) -> int:
    """Every key ever issued, revoked ones included."""
    return int(session.exec(select(func.count()).select_from(ApiKey)).one())


def count_active_api_keys(session: Session) -> int:
    query = select(func.count()).select_from(ApiKey).where(col(ApiKey.revoked_at).is_(None))
    return int(session.exec(query).one())


def list_api_keys(session: Session) -> list[ApiKey]:
    return list(session.exec(select(ApiKey).order_by(col(ApiKey.created_at))))


def revoke_api_key(session: Session, key: ApiKey) -> ApiKey:
    key.revoked_at = utcnow()
    session.add(key)
    session.flush()
    return key


# -- sessions and messages ------------------------------------------------------


def create_session(session: Session, agent: Agent, data: SessionCreate) -> ChatSession:
    chat_session = ChatSession(agent_id=agent.id, title=data.title or "New session")
    session.add(chat_session)
    session.flush()
    return chat_session


def get_session_by_id(session: Session, chat_session_id: str) -> ChatSession | None:
    return session.get(ChatSession, chat_session_id)


def list_sessions_for_agent(
    session: Session, agent_id: str, limit: int, offset: int
) -> tuple[list[ChatSession], int]:
    base = select(ChatSession).where(ChatSession.agent_id == agent_id)
    count = select(func.count()).select_from(ChatSession).where(ChatSession.agent_id == agent_id)
    total = session.exec(count).one()
    query = base.order_by(col(ChatSession.created_at)).offset(offset).limit(limit)
    items = list(session.exec(query))
    return items, int(total)


def delete_chat_session(session: Session, chat_session: ChatSession) -> None:
    """Remove a session with its messages and the runs that belong to it."""
    session.execute(delete(Run).where(col(Run.session_id) == chat_session.id))
    session.execute(delete(Message).where(col(Message.session_id) == chat_session.id))
    session.delete(chat_session)


def add_message(
    session: Session,
    chat_session_id: str,
    *,
    role: str,
    content: str | None,
    tool_calls: list[dict[str, object]] | None = None,
    tool_call_id: str | None = None,
    name: str | None = None,
) -> Message:
    message = Message(
        id=new_id(),
        session_id=chat_session_id,
        role=role,
        content=content,
        tool_calls=list(tool_calls) if tool_calls else None,
        tool_call_id=tool_call_id,
        name=name,
    )
    session.add(message)
    session.flush()
    return message


def list_messages(session: Session, chat_session_id: str) -> list[Message]:
    """The full transcript in replay order (used to seed a run)."""
    query = (
        select(Message)
        .where(Message.session_id == chat_session_id)
        .order_by(col(Message.created_at), col(Message.id))
    )
    return list(session.exec(query))


def list_messages_page(
    session: Session, chat_session_id: str, limit: int, offset: int
) -> tuple[list[Message], int]:
    """One page of a transcript, windowed in SQL rather than in Python."""
    count = (
        select(func.count()).select_from(Message).where(Message.session_id == chat_session_id)
    )
    query = (
        select(Message)
        .where(Message.session_id == chat_session_id)
        .order_by(col(Message.created_at), col(Message.id))
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(query)), int(session.exec(count).one())


# -- runs -----------------------------------------------------------------------


def create_run(
    session: Session,
    *,
    agent: Agent,
    text_input: str,
    chat_session_id: str | None,
) -> Run:
    run = Run(
        agent_id=agent.id,
        session_id=chat_session_id,
        input=text_input,
        model=agent.model,
        provider=agent.provider,
    )
    session.add(run)
    session.flush()
    return run


def mark_run_running(session: Session, run: Run, *, at: datetime | None = None) -> Run:
    run.status = "running"
    run.started_at = at or utcnow()
    session.add(run)
    session.flush()
    return run


def mark_run_finished(
    session: Session,
    run: Run,
    *,
    output: str | None = None,
    error: str | None = None,
    iterations: int | None = None,
    finish_reason: str | None = None,
    usage: dict[str, int] | None = None,
    trace: dict[str, object] | None = None,
) -> Run:
    run.status = "failed" if error else "completed"
    run.output = output
    run.error = error
    run.iterations = iterations
    run.finish_reason = finish_reason
    run.usage = usage
    run.trace = trace
    run.finished_at = utcnow()
    session.add(run)
    session.flush()
    return run


def get_run(session: Session, run_id: str) -> Run | None:
    return session.get(Run, run_id)


def _run_filters(
    agent_id: str | None, since: datetime | None, until: datetime | None
) -> list[ColumnElement[bool]]:
    """Filter on indexed creation timestamps, not start or completion times."""
    conditions: list[ColumnElement[bool]] = []
    if agent_id is not None:
        conditions.append(col(Run.agent_id) == agent_id)
    if since is not None:
        conditions.append(col(Run.created_at) >= since)
    if until is not None:
        conditions.append(col(Run.created_at) < until)
    return conditions


def list_runs(
    session: Session,
    agent_id: str | None,
    limit: int,
    offset: int,
    *,
    status: str | None = None,
    chat_session_id: str | None = None,
    newest_first: bool = False,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[list[Run], int]:
    conditions = _run_filters(agent_id, since, until)
    if status is not None:
        conditions.append(col(Run.status) == status)
    if chat_session_id is not None:
        conditions.append(col(Run.session_id) == chat_session_id)
    count = select(func.count()).select_from(Run).where(*conditions)
    total = session.exec(count).one()
    ordering = (
        (col(Run.created_at).desc(), col(Run.id).desc())
        if newest_first
        else (col(Run.created_at), col(Run.id))
    )
    query = select(Run).where(*conditions).order_by(*ordering).offset(offset).limit(limit)
    items = list(session.exec(query))
    return items, int(total)


def run_status_counts(
    session: Session,
    *,
    agent_id: str | None,
    since: datetime | None,
    until: datetime | None = None,
) -> dict[str, int]:
    """Number of runs per status inside the window."""
    query = (
        select(Run.status, func.count())
        .where(*_run_filters(agent_id, since, until))
        .group_by(col(Run.status))
    )
    return {status: int(count) for status, count in session.exec(query)}


def finished_run_metrics(
    session: Session,
    *,
    agent_id: str | None,
    since: datetime | None,
    until: datetime | None = None,
) -> list[tuple[Mapping[str, Any] | None, datetime | None, datetime | None]]:
    """``(usage, started_at, finished_at)`` of finished runs in the window.

    Only three small columns are loaded (never inputs, outputs or traces).
    """
    query = select(Run.usage, Run.started_at, Run.finished_at).where(
        col(Run.status).in_(("completed", "failed")),
        *_run_filters(agent_id, since, until),
    )
    return [(usage, started, finished) for usage, started, finished in session.exec(query)]
