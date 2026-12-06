"""API key management.

Keys are the only credential type: single-tenant self-hosted deployments
authenticate machines, not humans. Creating a key returns the plaintext
exactly once; afterwards only the prefix is visible.

Bootstrapping rule: while the key table is completely empty (no key has
ever been issued) and ``NEXUS_ALLOW_KEY_BOOTSTRAP`` is on, the first key can
be created without credentials. Revoked keys still count, so revoking keys
never re-opens the unauthenticated path. Operators who lose every key
recover with ``nexushub-api create-key`` on the server.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from .. import crud
from ..deps import CredentialsDep, SessionDep, SettingsDep, check_api_key, require_api_key
from ..errors import NotFoundError, UnauthorizedError
from ..schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyRead
from ..services import issue_api_key, revoke_api_key

router = APIRouter(prefix="/api-keys", tags=["api keys"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiKeyCreated)
def create_api_key(
    data: ApiKeyCreate,
    session: SessionDep,
    settings: SettingsDep,
    credentials: CredentialsDep,
) -> ApiKeyCreated:
    bootstrap = settings.allow_key_bootstrap and crud.count_api_keys(session) == 0
    if not bootstrap:
        check_api_key(credentials, session)
    issued = issue_api_key(session, data.name)
    if bootstrap and crud.count_api_keys(session) > 1:
        # Two unauthenticated bootstrap requests raced past the empty-table
        # check; neither may claim the deployment.
        session.rollback()
        raise UnauthorizedError("missing bearer api key")
    session.commit()
    session.refresh(issued.row)
    return ApiKeyCreated(
        id=issued.row.id,
        name=issued.row.name,
        prefix=issued.row.prefix,
        key=issued.plaintext,
        created_at=issued.row.created_at,
    )


@router.get("", response_model=list[ApiKeyRead], dependencies=[Depends(require_api_key)])
def list_api_keys(session: SessionDep) -> list[ApiKeyRead]:
    return [ApiKeyRead.model_validate(key) for key in crud.list_api_keys(session)]


@router.delete(
    "/{key_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)]
)
def delete_api_key(key_id: str, session: SessionDep) -> None:
    key = crud.get_api_key(session, key_id)
    if key is None:
        raise NotFoundError(f"api key '{key_id}' does not exist")
    revoke_api_key(session, key)
    session.commit()
