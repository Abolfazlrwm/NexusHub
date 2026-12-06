"""Discovery endpoints: which providers and tools agents can use.

Clients (the dashboard's agent builder, SDKs) read these instead of
hard-coding names, so a deployment that registers a custom provider or a
new built-in tool is reflected automatically.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from nexusagent import ProviderRegistry, ToolRegistry, register_builtin_tools
from pydantic import BaseModel

from ..deps import require_api_key

router = APIRouter(tags=["catalog"], dependencies=[Depends(require_api_key)])


class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class ProviderList(BaseModel):
    providers: list[str]


@router.get("/tools", response_model=list[ToolInfo])
def list_tools() -> list[ToolInfo]:
    """Tools every agent run has access to, with their JSON-Schema arguments."""
    registry = register_builtin_tools(ToolRegistry())
    return [
        ToolInfo(
            name=spec["function"]["name"],
            description=spec["function"]["description"],
            parameters=spec["function"]["parameters"],
        )
        for spec in registry.openai_schemas()
    ]


@router.get("/providers", response_model=ProviderList)
def list_providers() -> ProviderList:
    """Provider names accepted in an agent's ``provider`` field."""
    return ProviderList(providers=ProviderRegistry.available())
