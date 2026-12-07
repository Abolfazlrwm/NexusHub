# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| latest `main` | :white_check_mark: |
| `0.4.x` | :white_check_mark: |
| `0.3.x` | :white_check_mark: (security fixes) |
| `0.2.x` and older | :x: — upgrade: 0.2 has an authentication bypass fixed in 0.3.0 |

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
SQLite file. The operator's `OPENAI_API_KEY` is only ever sent to its own
endpoint (`OPENAI_BASE_URL` or the OpenAI default), never to a `base_url`
chosen by an agent.

The gateway enforces per-key rate limits (`NEXUS_RATE_LIMIT_PER_MINUTE`,
`NEXUS_RUN_RATE_LIMIT_PER_MINUTE`) per worker process; add a reverse-proxy
limit for a cluster-wide ceiling. Request bodies above
`NEXUS_MAX_REQUEST_BYTES` (1 MiB by default) are refused before they are
read, and every run is bounded by `NEXUS_RUN_TIMEOUT_SECONDS`. Responses
carry `nosniff`, `DENY` framing and `no-referrer` headers, and API
responses are `Cache-Control: no-store`. If you enable `/metrics`, set
`NEXUS_METRICS_TOKEN` or keep the endpoint on a private network. CORS is
never credentialed. Put
internet-facing deployments behind TLS and network-level access controls.
The bundled container runs as an unprivileged user with a read-only root
filesystem in `docker-compose.yml`.

## Automated checks

Every pull request runs CodeQL (Python and the GitHub Actions workflows),
and Dependabot tracks the Python, Actions and Docker base-image
dependencies weekly.

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Use GitHub's private vulnerability reporting (Repository -> Security ->
"Report a vulnerability") or a private GitHub message to @Abolfazlrwm.

You will receive an acknowledgement within a few days and a fix timeline
once the report is confirmed. Please include reproduction steps and the
affected component (`packages/nexusagent`, API, dashboard) if possible.
