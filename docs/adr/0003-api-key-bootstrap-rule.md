# ADR-0003 — Bearer API keys with a first-key bootstrap rule

- **Date:** 2026-11-22
- **Status:** Accepted

## Context

The alpha has no user accounts — a single operator self-hosts the gateway
and needs a way to call it from curl, the dashboard, or an SDK. Any
solution must let a fresh install be claimed securely without an email
flow, an admin UI, or an interactive setup wizard, and must never expose
a recoverable secret twice.

## Decision

Authentication is `Authorization: Bearer <key>`. Keys are random URL-safe
tokens with the `nx_` prefix; storage keeps only the SHA-256 hash and the
first `nx_` + 8 characters so listings stay identifiable without
revealing anything. `POST /api-keys` is the bootstrap: while the database
holds zero active keys it is open, and the plaintext key is returned
exactly once, in that response. From the second key onward the endpoint
requires an existing key like every other route. Revocation deletes the
key; rotation is create-new, switch callers, delete-old.

## Consequences

- A fresh deployment is claimable by whoever makes the first call — the
  docs say so plainly and treat the bootstrap window as the security
  boundary. When multi-tenant accounts arrive (dashboard milestone), keys
  gain an owner column, but the rule does not change shape.
- No password hashes, no reset flows, no sessions to expire; the entire
  auth surface is one dependency and one dependency injection point.
- The plaintext-never-stored guarantee is easy to keep because only one
  endpoint ever produces a plaintext key.
