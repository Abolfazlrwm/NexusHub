# Changelog

All notable changes to NexusHub are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Run history and statistics accept the same optional creation-time bounds:
  inclusive `since` and exclusive `until`. Statistics now include `until`.

### Fixed

- Naive timestamps on the stats endpoint are interpreted as UTC rather than
  reaching the database without a timezone. Invalid windows return a 422 response.

## [0.4.0] - 2026-12-07

Observability and bounded work: `nexushub-api 0.4.0`, `nexusagent 0.3.0`.
The HTTP API is backwards compatible; new limits are listed under
*Changed*.

### Added

- Prometheus metrics at `/metrics` (opt-in with `NEXUS_METRICS_ENABLED`,
  optional `NEXUS_METRICS_TOKEN`): HTTP requests and latency by route
  template, runs by status and mode, run duration, tokens, rate-limit
  rejections, build info.
- Structured JSON logging for `nexushub-api serve` (`NEXUS_LOG_FORMAT=json`,
  `NEXUS_LOG_LEVEL`); access lines carry `request_id`, `method`, `path`,
  `status` and `duration_ms` as fields.
- engine: `AgentConfig.max_run_seconds` wall-clock run budget and
  `RunTimeoutError`; the gateway applies it via
  `NEXUS_RUN_TIMEOUT_SECONDS` (default 600).
- `nexushub-api openapi [-o FILE]` and the committed contract
  `docs-site/openapi.json`, checked against the code in CI.
- CI: coverage measured and enforced at 90% on every matrix entry (engine
  94%, gateway 97%), CodeQL for Python and workflows, grouped Dependabot
  updates including the Docker base image; the container smoke test runs
  the documented example walkthrough.

### Security

- Request bodies above `NEXUS_MAX_REQUEST_BYTES` (1 MiB) are refused with
  `413` before being read; chunked bodies are cut off as they stream.
- Every response carries `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`; `/v1`
  responses default to `Cache-Control: no-store` (key creation returns a
  plaintext credential).
- CodeQL findings addressed: third-party actions in the image-publishing
  job are pinned to commit SHAs; workflows declare least-privilege
  `permissions`; an unusable stored provider configuration no longer
  echoes the raw Python exception text to the client (it is logged).
  The SHA-256 API-key hash alert is documented as intended: keys are
  192-bit random tokens, not passwords.

### Changed

- Runs are bounded by a 600 s wall-clock budget by default; set
  `NEXUS_RUN_TIMEOUT_SECONDS=0` to disable.
- Request bodies are capped at 1 MiB by default
  (`NEXUS_MAX_REQUEST_BYTES=0` disables).
- `nexushub-api serve` no longer prints uvicorn's access log; the
  gateway's own `nexushub_api.access` log (with request ids) replaces it.
- `nexushub-api` requires `nexusagent>=0.3.0,<0.4` and `prometheus-client`.

### Fixed

- Errors raised by the framework itself (404 for unknown routes, 405, 400)
  answered `{"detail": ...}` instead of the documented error envelope.
- A lost agent-name race answered 500 instead of the documented 409 (the
  constraint fired at flush, before the guarded commit).
- Unhandled-exception 500s lacked the `X-Request-ID` header.
- Database engines were never disposed, leaking pooled connections at
  shutdown.
- Malformed JSON bodies report "request body is not valid JSON".
- The example walkthrough relied on the HTTP bootstrap that docker compose
  disables; it now accepts a CLI-minted key (`NX_KEY`).
- Release images are built with Node 24 versions of the Docker actions.
- Tests no longer perform HTTP calls inside `assert` statements (they would
  be skipped under `python -O`).

## [0.3.0] - 2026-12-06

Security and production-hardening release: `nexushub-api 0.3.0`,
`nexusagent 0.2.0`. **Upgrading from 0.2.x is strongly recommended** — it
fixes an authentication bypass and a credential-exfiltration path. The
HTTP API is backwards compatible; behaviour changes are listed under
*Changed*.

### Security

- **Auth bypass:** revoking every API key re-opened unauthenticated key
  minting on a live deployment. The bootstrap now applies only while no key
  has ever been issued, can be disabled (`NEXUS_ALLOW_KEY_BOOTSTRAP=false`),
  cannot be won twice by racing requests, and the last active key cannot be
  revoked over HTTP.
- **Credential exfiltration:** the operator's `OPENAI_API_KEY` was attached
  to requests for any agent-chosen `base_url`. It is now only sent to its
  own endpoint.
- **Event-loop DoS:** a short calculator expression such as
  `(9**9999)**999` burned ~18 s of CPU inside the event loop. Integer growth
  is now bounded before it is computed.
- `provider_config` is validated on write (`base_url`, `api_key`,
  `timeout`, `max_retries`, `default_headers`, 16 KB cap) and the provider
  name must be registered.
- Per-key rate limits: all authenticated requests and, separately, run
  creation (`429 rate_limited` with `Retry-After`).
- CORS is no longer credentialed and allows only the methods and headers
  the API uses.

### Added

- Versioned schema migrations (Alembic, shipped in the wheel). v0.2
  databases are detected and upgraded in place; `0002` adds indexes for
  run history, analytics and transcript replay.
- Operator CLI `nexushub-api`: `create-key`, `list-keys`, `revoke-key`,
  `migrate [--check]`, `serve`.
- `GET /v1/stats`: run counts per status, error rate, token totals and
  latency mean/p50/p95/max, filterable by agent and time.
- `GET /v1/runs` filters: `status`, `session_id`, `order=asc|desc`.
- `GET /v1/tools` and `GET /v1/providers` discovery endpoints.
- `GET /readyz` readiness probe (database check).
- `X-Request-ID` on every response, in error envelopes
  (`error.request_id`) and in the `nexushub_api.access` log.
- `X-Run-Id` header on streamed runs; `run_failed` events carry `run_id`.
- engine: `OpenAICompatProvider` retries timeouts, dropped connections and
  HTTP 408/429/5xx with bounded, jittered backoff, honouring `Retry-After`
  (`max_retries`, `retry_base_delay`, `retry_max_delay`); exposed per
  agent as `provider_config.max_retries`.
- Non-root Docker image with healthcheck, `docker-compose.yml` (SQLite)
  and `docker-compose.postgres.yml`; `postgres` extra (psycopg 3).
- CI: full gateway suite on PostgreSQL 17, container build + smoke test
  (SQLite and compose/PostgreSQL), engine tests on Windows; releases
  attach `SHA256SUMS.txt` and publish the image to GHCR.

### Changed

- The unauthenticated key bootstrap no longer re-opens after keys are
  revoked, and `DELETE /v1/api-keys/{id}` answers `409` for the last
  active key.
- Rate limits are on by default (600 requests and 60 runs per minute per
  key and worker); set them to `0` to restore unlimited behaviour.
- Streamed runs now store the full engine trace (model calls included),
  identical to synchronous runs.
- The provider retries transient failures twice by default; set
  `provider_config.max_retries` to `0` for the old fail-fast behaviour.
- `last_used_at` on API keys has one-minute resolution.
- `nexushub-api` requires `nexusagent>=0.2.0,<0.3` and `alembic`.

### Fixed

- Streamed runs left `running` forever when the client disconnected
  (cancellation was never handled); `run_finished` was sent before the run
  was persisted.
- `PATCH`ing back a `GET` response replaced stored secrets with their masks.
- Invalid `provider_config` values crashed runs with an unhandled error and
  left them `running`; such runs now fail cleanly.
- Every run leaked the provider's HTTP connection pool.
- engine: `current_datetime` failed for every timezone, UTC included, on
  Windows (no system tz database); `tzdata` is now a Windows dependency.
- Python 3.10 type-check failure with older sqlmodel releases.

### Performance

- Transcript pages are windowed in SQL instead of loading whole sessions.
- Agent and session deletes are four set-based statements instead of one
  per message and run.
- Authenticated reads no longer write `last_used_at` on every request.

### Documentation

- Gateway README, `.env.example`, architecture, ADR-0003, SECURITY and
  CONTRIBUTING describe the implemented behaviour; the docs-site API
  reference was corrected to the real `/v1` routes.
- Earlier unreleased notes: the release workflow smoke-tests both wheels;
  the bootstrap boundary and at-rest storage of explicit provider secrets
  are documented.

## [0.2.0] - 2026-12-03

The API gateway milestone, plus a round of hardening across both packages.

### Added

- `nexushub-api` gateway: FastAPI app factory with typed `NEXUS_`-prefixed
  settings and SQLModel persistence (agents, api keys, chat sessions,
  messages, runs) on SQLite or Postgres
- Agent, session, message, run and api-key CRUD endpoints with pagination
  and one stable error envelope
- Bearer API-key authentication: SHA-256 hashed keys, plaintext shown once,
  revocation, `last_used_at` tracking and first-key bootstrap rule
- Run execution bridged to the nexusagent runtime: provider resolution per
  agent (`provider_config` overrides, `OPENAI_*` env fallback), built-in
  tools, session history replay and transcript persistence
- SSE streaming endpoint forwarding the engine event protocol verbatim
  (`run_started` ... `run_finished`, plus `run_failed` on upstream errors)
- Per-run observability: status, usage, finish reason and trace JSON
- Tag-driven release workflow building wheels for both packages
  (`release.yml`), pre-commit hooks, CODEOWNERS and a `.env.example`

### Fixed

- engine: `pow()` and `**` now share the exponent cap, and oversized
  results surface as a soft "too large" error instead of leaking Python
  internals to the model
- engine: sliding-window memory trims whole turns — an assistant message
  requesting tool calls is never separated from its tool results
- engine: streamed usage is parsed from any chunk (and no longer reset by
  usage-less heartbeats); `stream_options` respects caller overrides;
  mid-stream disconnects map to `ProviderError`; providers can be closed
  via `aclose()`
- engine: malformed tool-call arguments are repaired before replay,
  content-less assistant messages serialize validly, `Usage` works with
  `sum()`, empty run input is rejected up front
- gateway: streamed runs replay session history and persist the exchange
  (previously every streamed run into an existing session lost its messages)
- gateway: run rows are committed before execution and SQLite runs on WAL
  with a busy timeout, so a long provider call no longer locks the database
- gateway: 422 validation errors and unexpected exceptions use the standard
  error envelope (`NEXUS_DEBUG` controls 500 detail); deletes cascade;
  name races answer 409; secret masking covers nested `provider_config`
  keys; message ids are time-prefixed so replay order is stable

## [0.1.0] - 2026-11-02

### Added

- **nexusagent runtime core** (`packages/nexusagent`), the engine NexusHub is built on:
  - Core conversation types with OpenAI wire-format serialization, tolerant of
    malformed tool-call arguments
  - Immutable, validated `AgentConfig`
  - Agent loop: model calls, tool calling (parallel by default), memory
    seeding, iteration budget, soft tool failures, full per-step traces
  - Streaming runs with a typed event protocol (`text_delta`,
    `tool_call_started/finished`, `run_finished`)
  - OpenAI-compatible provider for any `/chat/completions` endpoint
    (OpenAI, OpenRouter, vLLM, LM Studio, Ollama) with SSE streaming,
    incremental tool-call reassembly and typed error mapping
  - In-memory conversation history with sliding-window trimming that pins
    system messages
  - Built-in tools: safe AST-based calculator, current datetime with IANA
    timezones, UUID generator
  - 97 tests, ruff-clean, fully type-checked; GitHub Actions CI on
    Python 3.10–3.13

### Planned

- RAG pipeline: document ingestion, embeddings, pgvector retrieval
- Async job queue on Redis + arq
- Eval engine: YAML datasets, parallel runs, scoring, comparison reports
- Next.js dashboard: agent builder, chat playground, trace viewer, eval reports
- One-command self-hosting via docker compose

[Unreleased]: https://github.com/Abolfazlrwm/NexusHub/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.4.0
[0.3.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.3.0
[0.2.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.2.0
[0.1.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.1.0
