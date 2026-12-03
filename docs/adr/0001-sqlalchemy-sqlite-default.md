# ADR-0001 — Store everything on SQLAlchemy, SQLite by default

- **Date:** 2026-11-18
- **Status:** Accepted

## Context

The gateway persists agents, sessions, messages, runs and API keys. The
platform is self-hosted and the alpha's promise is "a working gateway in
two commands", but the target platform is PostgreSQL (and, with the RAG
milestone, pgvector). Whatever storage layer is chosen now has to survive
that transition without a rewrite.

## Decision

All persistence goes through SQLAlchemy models — no raw SQL anywhere in
the routers or CRUD layer. The connection string comes from
`NEXUS_DATABASE_URL` and defaults to `sqlite:///./nexushub.db`, so the
first run needs no database server. Pointing the variable at a PostgreSQL
URL switches the platform over unchanged; the SQLite-specific settings
(WAL journal mode, a generous busy timeout) are applied only when the URL
names sqlite.

## Consequences

- Local start stays a single command; no infra to install before the
  first request works.
- Postgres support is a URL change, not a migration project — the RAG
  milestone can add pgvector columns on the same models.
- We accept the ORM's opinions instead of hand-tuned SQL; if a query ever
  becomes a bottleneck we can drop to Core-level constructs in one place.
- SQLite remains explicitly a dev/default backend, not a production
  recommendation — the README says so plainly.
