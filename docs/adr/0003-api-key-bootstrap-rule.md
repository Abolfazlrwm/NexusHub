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
revealing anything. `POST /api-keys` is the bootstrap: while the key table
is completely empty it is open, and the plaintext key is returned exactly
once, in that response. From the second key onward the endpoint requires
an existing key like every other route. Revocation sets `revoked_at`
(rows are kept for auditing); rotation is create-new, switch callers,
revoke-old.

### Amendment (v0.3.0)

The original rule opened the bootstrap whenever zero *active* keys existed.
Revoking every key therefore re-opened unauthenticated key minting on a
live deployment — an authentication bypass. The rule is now:

- the bootstrap applies only while **no key has ever been issued**
  (revoked keys count), and can be switched off entirely with
  `NEXUS_ALLOW_KEY_BOOTSTRAP=false`;
- the last active key cannot be revoked over HTTP (409), so an operator
  cannot lock every caller out by accident;
- `nexushub-api create-key` mints keys directly against the database, for
  claiming a deployment without any bootstrap window and for recovery.

## Consequences

- A fresh deployment with the bootstrap enabled is claimable by whoever
  makes the first call — the docs say so plainly and treat the bootstrap
  window as the security boundary. Operators who mint the first key with
  the CLI and disable the bootstrap have no such window. When multi-tenant accounts arrive (dashboard milestone), keys
  gain an owner column, but the rule does not change shape.
- No password hashes, no reset flows, no sessions to expire; the entire
  auth surface is one dependency and one dependency injection point.
- The plaintext-never-stored guarantee is easy to keep because only one
  endpoint ever produces a plaintext key.
