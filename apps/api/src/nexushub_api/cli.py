"""Operator command line for the NexusHub gateway.

Runs against the same database the server uses (``NEXUS_DATABASE_URL`` or
``.env``), so an operator with shell access can mint the first key without
opening the unauthenticated bootstrap window, recover after losing every
key, audit keys and start the server::

    nexushub-api create-key ops-laptop
    nexushub-api list-keys
    nexushub-api revoke-key <key-id>
    nexushub-api migrate [--check]
    nexushub-api serve --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from sqlmodel import Session

from . import __version__, crud
from .db import engine_from_settings, init_db
from .errors import ApiError
from .logging_config import build_log_config
from .migrate import current_revision, head_revision, upgrade_database
from .services import issue_api_key, revoke_api_key
from .settings import Settings


def _session(settings: Settings) -> Session:
    engine = engine_from_settings(settings)
    init_db(engine)
    return Session(engine)


def _create_key(settings: Settings, args: argparse.Namespace) -> int:
    with _session(settings) as session:
        issued = issue_api_key(session, args.name)
        session.commit()
        print(f"created api key '{issued.row.name}' (id {issued.row.id})", file=sys.stderr)
        print("store it now; it will not be shown again:", file=sys.stderr)
        # Only the key itself goes to stdout so it can be captured by scripts.
        print(issued.plaintext)
    return 0


def _list_keys(settings: Settings, _args: argparse.Namespace) -> int:
    with _session(settings) as session:
        keys = crud.list_api_keys(session)
        if not keys:
            print("no api keys")
            return 0
        print(f"{'ID':<34} {'PREFIX':<13} {'STATUS':<8} {'LAST USED':<20} NAME")
        for key in keys:
            status = "revoked" if key.revoked_at else "active"
            last_used = key.last_used_at.strftime("%Y-%m-%d %H:%M") if key.last_used_at else "-"
            print(f"{key.id:<34} {key.prefix:<13} {status:<8} {last_used:<20} {key.name}")
    return 0


def _revoke_key(settings: Settings, args: argparse.Namespace) -> int:
    with _session(settings) as session:
        key = crud.get_api_key(session, args.key_id)
        if key is None:
            print(f"error: api key '{args.key_id}' does not exist", file=sys.stderr)
            return 1
        try:
            revoke_api_key(session, key)
        except ApiError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        session.commit()
        print(f"revoked api key '{key.name}' ({key.id})")
    return 0


def _migrate(settings: Settings, args: argparse.Namespace) -> int:
    engine = engine_from_settings(settings)
    before = current_revision(engine)
    head = head_revision()
    if args.check:
        if before == head:
            print(f"database is up to date (revision {head})")
            return 0
        print(f"database is at {before or 'an unversioned schema'}; latest is {head}")
        return 1
    after = upgrade_database(engine)
    if before == after:
        print(f"database already up to date (revision {after})")
    else:
        print(f"migrated database from {before or 'empty/unversioned'} to {after}")
    return 0


def _openapi(settings: Settings, args: argparse.Namespace) -> int:
    from .main import create_app
    from .openapi import render_openapi

    document = render_openapi(create_app(settings))
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(document)
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(document)
    return 0


def _serve(settings: Settings, args: argparse.Namespace) -> int:
    import os

    import uvicorn

    # The app builds its own Settings from the environment in each worker;
    # make a --database-url override visible to them.
    os.environ["NEXUS_DATABASE_URL"] = settings.database_url

    uvicorn.run(
        "nexushub_api.main:app",
        host=args.host,
        port=args.port,
        workers=args.workers,
        proxy_headers=True,
        log_config=build_log_config(settings.log_format, settings.log_level),
        # The gateway's own nexushub_api.access log replaces uvicorn's.
        access_log=False,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexushub-api", description="Operate a NexusHub API gateway."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--database-url",
        help="override NEXUS_DATABASE_URL for this command",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-key", help="mint a new api key and print it once")
    create.add_argument("name", help="label shown in key listings, e.g. 'ci' or 'dashboard'")
    create.set_defaults(handler=_create_key)

    listing = commands.add_parser("list-keys", help="list api keys (never the secrets)")
    listing.set_defaults(handler=_list_keys)

    revoke = commands.add_parser("revoke-key", help="revoke an api key by id")
    revoke.add_argument("key_id")
    revoke.set_defaults(handler=_revoke_key)

    migrate = commands.add_parser("migrate", help="apply pending database schema migrations")
    migrate.add_argument(
        "--check",
        action="store_true",
        help="only report; exit 1 if migrations are pending (for CI / deploy gates)",
    )
    migrate.set_defaults(handler=_migrate)

    openapi = commands.add_parser("openapi", help="print the OpenAPI schema (JSON)")
    openapi.add_argument("--output", "-o", help="write to this file instead of stdout")
    openapi.set_defaults(handler=_openapi)

    serve = commands.add_parser("serve", help="run the gateway with uvicorn")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--workers", type=int, default=1)
    serve.set_defaults(handler=_serve)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {"database_url": args.database_url} if args.database_url else {}
    settings = Settings(**overrides)
    return int(args.handler(settings, args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
