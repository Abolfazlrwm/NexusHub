"""Agent CRUD endpoints."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, status
from sqlalchemy.exc import IntegrityError

from .. import crud
from ..deps import PageParams, SessionDep, require_api_key
from ..errors import ConflictError, NotFoundError
from ..models import Agent
from ..pagination import Page
from ..schemas import AgentCreate, AgentRead, AgentUpdate

router = APIRouter(prefix="/agents", tags=["agents"], dependencies=[Depends(require_api_key)])


def _get_or_404(session: SessionDep, agent_id: str) -> Agent:
    agent = crud.get_agent(session, agent_id)
    if agent is None:
        raise NotFoundError(f"agent '{agent_id}' does not exist")
    return agent


@contextmanager
def _name_conflicts_as_409(session: SessionDep, name: str) -> Iterator[None]:
    """Map a lost name race to 409, wherever the write surfaces it.

    The pre-insert name check catches the common case, but two concurrent
    writers can still slip past it; the unique constraint is the final say.
    The violation can surface at ``flush()`` (inside the CRUD helper) or at
    ``commit()``, so the whole write is guarded, not just the commit.
    """
    try:
        yield
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(f"agent name '{name}' is already taken") from exc


@router.post("", status_code=status.HTTP_201_CREATED, response_model=AgentRead)
def create_agent(data: AgentCreate, session: SessionDep) -> Agent:
    if crud.get_agent_by_name(session, data.name) is not None:
        raise ConflictError(f"agent name '{data.name}' is already taken")
    with _name_conflicts_as_409(session, data.name):
        agent = crud.create_agent(session, data)
    session.refresh(agent)
    return agent


@router.get("", response_model=Page[AgentRead])
def list_agents(params: PageParams, session: SessionDep) -> Page[AgentRead]:
    limit, offset = params
    agents, total = crud.list_agents(session, limit, offset)
    return Page(
        items=[AgentRead.model_validate(agent) for agent in agents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{agent_id}", response_model=AgentRead)
def get_agent(agent_id: str, session: SessionDep) -> Agent:
    return _get_or_404(session, agent_id)


@router.patch("/{agent_id}", response_model=AgentRead)
def update_agent(agent_id: str, data: AgentUpdate, session: SessionDep) -> Agent:
    agent = _get_or_404(session, agent_id)
    if data.name is not None and data.name != agent.name:
        existing = crud.get_agent_by_name(session, data.name)
        if existing is not None and existing.id != agent.id:
            raise ConflictError(f"agent name '{data.name}' is already taken")
    with _name_conflicts_as_409(session, data.name or agent.name):
        agent = crud.update_agent(session, agent, data)
    session.refresh(agent)
    return agent


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(agent_id: str, session: SessionDep) -> None:
    agent = _get_or_404(session, agent_id)
    crud.delete_agent(session, agent)
    session.commit()
