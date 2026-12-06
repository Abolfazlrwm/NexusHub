"""API key issuing and revocation rules, shared by HTTP and the CLI.

Keeping the rules here means the router and the operator CLI cannot drift
apart: both mint keys the same way and both refuse to revoke the last
active credential.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session

from .. import crud
from ..errors import ConflictError
from ..models import ApiKey
from ..security import generate_api_key, hash_api_key, key_prefix


@dataclass(frozen=True)
class IssuedKey:
    """A freshly created key row plus the plaintext shown exactly once."""

    row: ApiKey
    plaintext: str


def issue_api_key(session: Session, name: str) -> IssuedKey:
    """Create a key row (flushed, not committed) and return its plaintext."""
    plaintext = generate_api_key()
    row = crud.create_api_key(
        session, name=name, key_hash=hash_api_key(plaintext), prefix=key_prefix(plaintext)
    )
    return IssuedKey(row=row, plaintext=plaintext)


def revoke_api_key(session: Session, key: ApiKey) -> ApiKey:
    """Revoke ``key`` unless it is the last active credential.

    Revoking the last active key would lock every HTTP caller out for good
    (the unauthenticated bootstrap only applies to an empty key table), so
    it is refused; create a replacement first, or use the CLI.
    """
    if key.revoked_at is not None:
        raise ConflictError(f"api key '{key.id}' is already revoked")
    if crud.count_active_api_keys(session) <= 1:
        raise ConflictError(
            "refusing to revoke the last active api key; create a replacement first "
            "(or run `nexushub-api create-key` on the server)"
        )
    return crud.revoke_api_key(session, key)
