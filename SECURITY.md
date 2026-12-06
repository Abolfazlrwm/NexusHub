# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| latest `main` | :white_check_mark: |
| older releases | :x: |

## Deployment security notes

The API gateway uses high-entropy bearer keys and stores only their SHA-256
hashes. There is one deliberate bootstrap exception: while no key has
ever been issued, the first key can be created without authentication.
Revoking keys never re-opens this window. To avoid it entirely, mint the
first key on the server with `nexushub-api create-key <name>` and set
`NEXUS_ALLOW_KEY_BOOTSTRAP=false`. Otherwise keep a new gateway private or
behind an access-controlled network until the first key has been created
and safely stored. Revoke a key promptly if it is exposed (create its
replacement first: the last active key cannot be revoked over HTTP).

Provider credentials supplied through environment variables are not stored
in the database by default. An agent's explicit `provider_config`, however,
is persisted as JSON; API responses redact secret-looking values, but the
stored values are not encrypted by that masking. Prefer environment-based
provider credentials and protect the database, its backups, and any local
SQLite file. Put internet-facing deployments behind TLS and network-level
access controls, and apply rate limiting at the gateway or reverse proxy.

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Use GitHub's private vulnerability reporting (Repository -> Security ->
"Report a vulnerability") or a private GitHub message to @Abolfazlrwm.

You will receive an acknowledgement within a few days and a fix timeline
once the report is confirmed. Please include reproduction steps and the
affected component (`packages/nexusagent`, API, dashboard) if possible.
