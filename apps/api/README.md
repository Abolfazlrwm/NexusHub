# nexushub-api — the NexusHub API gateway

A FastAPI gateway in front of the [`nexusagent`](../../packages/nexusagent) runtime:
agents, chat sessions, runs and API keys, persisted with SQLModel and streamed
over SSE.

The gateway owns **persistence and transport**; the engine owns **agent
behaviour**. Everything the gateway knows about running agents comes from the
`nexusagent` public API — the runtime is never re-implemented here.

## Install

```bash
pip install -e "packages/nexusagent[dev]" -e "apps/api[dev]"
# PostgreSQL driver (optional):
pip install -e "apps/api[postgres]"
```

## Run

```bash
nexushub-api create-key admin          # claim the deployment; prints the key once
nexushub-api serve --port 8000         # or: uvicorn nexushub_api.main:app --port 8000
```

Interactive docs: <http://127.0.0.1:8000/docs>

### With Docker

```bash
docker compose up -d --build
docker compose exec api nexushub-api create-key admin
# PostgreSQL instead of SQLite:
POSTGRES_PASSWORD=change-me docker compose -f docker-compose.yml \
  -f docker-compose.postgres.yml up -d --build
```

The image runs as an unprivileged user (uid 10001), keeps SQLite data on
the `/data` volume, migrates the schema once at start-up and reports health
through `/readyz`. Any argument other than `serve` is passed to the CLI:
`docker run --rm -v nexushub-data:/data IMAGE list-keys`.

## Operator CLI

| Command | Purpose |
| --- | --- |
| `nexushub-api create-key NAME` | Mint a key (plaintext on stdout, once) |
| `nexushub-api list-keys` | Id, prefix, status, last use — never secrets |
| `nexushub-api revoke-key ID` | Revoke (refuses the last active key) |
| `nexushub-api migrate [--check]` | Apply pending migrations; `--check` exits 1 if any are pending |
| `nexushub-api openapi [-o FILE]` | Print the OpenAPI schema (deterministic JSON) |
| `nexushub-api serve [--host --port --workers]` | Run uvicorn |

Every command accepts `--database-url` to override `NEXUS_DATABASE_URL`.

## Configuration

All settings are `NEXUS_`-prefixed environment variables (or a `.env` file):

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXUS_DATABASE_URL` | `sqlite:///./nexushub.db` | SQLAlchemy URL; Postgres: `postgresql+psycopg://user:pass@host/db` |
| `NEXUS_AUTO_MIGRATE` | `true` | Apply migrations at start-up; set `false` with several workers and run `nexushub-api migrate` once |
| `NEXUS_ALLOW_KEY_BOOTSTRAP` | `true` | Allow the unauthenticated first key while no key was ever issued |
| `NEXUS_RATE_LIMIT_PER_MINUTE` | `600` | Authenticated requests per minute per key (`0` disables) |
| `NEXUS_RUN_RATE_LIMIT_PER_MINUTE` | `60` | Run creations per minute per key (`0` disables) |
| `NEXUS_RUN_TIMEOUT_SECONDS` | `600` | Wall-clock budget per run, model and tool calls included (`0` disables) |
| `NEXUS_MAX_REQUEST_BYTES` | `1048576` | Larger request bodies get `413` before they are read (`0` disables) |
| `NEXUS_METRICS_ENABLED` | `false` | Expose Prometheus metrics at `/metrics` |
| `NEXUS_METRICS_TOKEN` | — | If set, `/metrics` requires `Authorization: Bearer <token>` |
| `NEXUS_LOG_FORMAT` | `text` | `json` for one JSON object per log line (`nexushub-api serve`) |
| `NEXUS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` (`nexushub-api serve`) |
| `NEXUS_DEBUG` | `false` | Include exception text in 500 envelopes |
| `NEXUS_CORS_ORIGINS` | localhost:3000 | Browser origins allowed to call the API (JSON list) |
| `NEXUS_DEFAULT_PAGE_SIZE` | `20` | Page size when a request omits `limit` |

Rate limits are enforced per process: with N workers the effective ceiling
is N times the setting. Put a reverse proxy in front for a global limit.

### Provider credentials and `provider_config`

Runs read `OPENAI_API_KEY` / `OPENAI_BASE_URL` from the environment unless
an agent's `provider_config` overrides them. The environment key is only
ever sent to the environment's endpoint (or the OpenAI default when
`OPENAI_BASE_URL` is unset): an agent that points `base_url` at another
host must bring its own `api_key`.

| Key | Type | Validation |
| --- | --- | --- |
| `base_url` | string | absolute `http(s)` URL without embedded credentials |
| `api_key` | string | masked as `***abcd` in every response |
| `timeout` | number | seconds, `0 < timeout <= 600` |
| `max_retries` | integer | `0`–`10`; transient provider errors are retried with backoff |
| `default_headers` | object | string → string |

Unknown keys are stored untouched; the whole object is capped at 16 KB.
Sending back a masked value (`"***abcd"`) keeps the stored secret, so a
read-modify-write client cannot destroy it. **An explicit
`provider_config` is stored in the database** — masking is not encryption
at rest; prefer environment variables and protect database files and
backups.

## Authentication

Bearer API keys: `Authorization: Bearer nx_...`.

- `POST /v1/api-keys` returns the plaintext **exactly once**; only a
  SHA-256 hash is stored.
- **Bootstrap:** while no key has ever been issued (and
  `NEXUS_ALLOW_KEY_BOOTSTRAP` is on) the first key can be created without
  credentials. Revoking keys never re-opens this window. The safest setup
  mints the first key with the CLI and disables the bootstrap — the
  bundled `docker-compose.yml` does exactly that.
- The last active key cannot be revoked over HTTP (`409`); create its
  replacement first. `nexushub-api create-key` recovers a locked-out
  deployment.
- Missing or unknown keys answer `401`, revoked keys `403`, exhausted
  rate limits `429` with `Retry-After`, oversized bodies `413`.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Liveness (no auth) |
| `GET` | `/readyz` | Readiness: database reachable, else `503` (no auth) |
| `GET` | `/version` | Service version (no auth) |
| `GET` | `/metrics` | Prometheus metrics (only when enabled; optional bearer token) |
| `POST` | `/v1/api-keys` | Create a key (bootstrap rule above) |
| `GET` / `DELETE` | `/v1/api-keys[/{id}]` | List / revoke keys |
| `GET` | `/v1/providers` | Provider names accepted in `agent.provider` |
| `GET` | `/v1/tools` | Built-in tools with their JSON-Schema arguments |
| `POST` / `GET` | `/v1/agents` | Create / page agents |
| `GET` / `PATCH` / `DELETE` | `/v1/agents/{id}` | Read / update / delete an agent (cascades) |
| `POST` / `GET` | `/v1/agents/{id}/sessions` | Open / list chat sessions |
| `GET` / `DELETE` | `/v1/sessions/{id}` | Session detail / delete with messages and runs |
| `GET` | `/v1/sessions/{id}/messages` | Stored transcript (paginated) |
| `POST` | `/v1/agents/{id}/runs` | Execute a run synchronously |
| `POST` | `/v1/agents/{id}/runs/stream` | Execute a run, streaming SSE events |
| `GET` | `/v1/runs` | Page runs; filters `agent_id`, `status`, `session_id`, `order=asc\|desc`, `since`, `until` |
| `GET` | `/v1/runs/{id}` | Run detail with usage and full trace |
| `GET` | `/v1/stats` | Run counts, error rate, tokens, latency p50/p95; filters `agent_id`, `since`, `until` |

### Compare the same run window

Use identical filters to reconcile a count with the underlying runs. For example,
these requests select runs **created** between 01:00 and 03:00 UTC on 1 January 2026:

```http
GET /v1/stats?since=2026-01-01T01:00:00Z&until=2026-01-01T03:00:00Z
GET /v1/runs?since=2026-01-01T01:00:00Z&until=2026-01-01T03:00:00Z&limit=25&order=desc
```

- Compare `runs.total` with the history page's `total`, not its page length. Use the
  same `agent_id` on both if needed. History-only filters such as `status` narrow
  that page further. These are separate requests, not a transaction snapshot.
- `since` includes its boundary. `until` excludes it. Omit either for an open end.
  A run created at 03:00 belongs to the next window even if it finishes later.
- A missing offset means UTC. An offset such as `2026-01-01T04:30:00+03:30`
  denotes the same start; URL-encode the plus as `%2B` in a raw query string.
  The response reports normalized UTC bounds. Invalid, equal or reversed bounds
  return HTTP 422 with `error.code` set to `validation_error`.

### The run contract

A run request answers `201` as soon as the agent and session exist — what
the model actually did lives on the run resource, not the HTTP status. When
the provider is unreachable (after the provider's own retries) the run is
stored with `status="failed"` and an `error` string, so clients can poll
`GET /v1/runs/{id}` for a durable answer. A run never stays `running`
after its request ends — including when a streaming client disconnects.

SSE streams emit the engine's event protocol verbatim — `run_started`,
`iteration_started`, `text_delta`, `tool_call_started`,
`tool_call_finished`, `run_finished` — plus `run_failed` (with `run_id`)
on errors. The stored run's id is returned in the `X-Run-Id` response
header, and the run is persisted *before* `run_finished` is sent.
Streamed and synchronous runs store the same full trace.

### Sessions and history

Sessions are the persistence side of conversations. The engine re-seeds its
system prompt every run; the database stores only the actual exchange
(`user`, `assistant`, `tool` messages), and each run in the same session
replays that transcript before executing — on the streaming endpoint too.

## Operations

- **Request ids.** Every response carries `X-Request-ID` (a well-formed
  incoming one is reused). Error envelopes include it as
  `error.request_id`, and the `nexushub_api.access` logger records method,
  path, status, duration and id for every request.
- **Migrations.** The schema is versioned with Alembic; migrations ship
  in the package. Databases created by v0.2.x are detected and upgraded in
  place without data loss. Back up the database before upgrading in
  production, as with any schema change.
- **Health.** `/healthz` is pure liveness; `/readyz` checks the database
  and is what the container healthcheck uses.
- **Metrics.** With `NEXUS_METRICS_ENABLED=true`, `/metrics` exposes
  `nexushub_http_requests_total` and `nexushub_http_request_duration_seconds`
  (by method, route *template* and status), `nexushub_runs_total` (by status
  and mode), `nexushub_run_duration_seconds`, `nexushub_run_tokens_total`,
  `nexushub_rate_limited_requests_total` and `nexushub_build_info`. Metrics
  are per process; scrape each worker (the image runs one by default).
- **Logs.** `NEXUS_LOG_FORMAT=json` makes `nexushub-api serve` emit one JSON
  object per line; access lines carry `request_id`, `method`, `path`,
  `status` and `duration_ms` as fields.
- **Time budget.** Every run is bounded by `NEXUS_RUN_TIMEOUT_SECONDS`; a run
  over budget is stored as `failed` ("run exceeded its time budget").
- **API contract.** `docs-site/openapi.json` is the committed schema; a test
  fails when the code drifts from it (`make openapi` regenerates it).

## Design notes

- **Error envelope**: every error — including framework errors such as
  `404` for unknown routes, `405` and `413` — is
  `{"error": {"code": "...", "message": "...", "request_id": "..."}}`;
  clients read `code`.
- **Response headers**: every response carries `X-Request-ID`,
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and
  `Referrer-Policy: no-referrer`; `/v1` responses default to
  `Cache-Control: no-store`.
- **Engine failures are upstream**: `NexusAgentError` maps to `502`;
  configuration mistakes map to `500` (deployment problem, not client's).
- **Dependency seams**: settings come from `app.state`, the provider factory
  is a dependency — tests override both without monkey-patching.

See `examples/api_flow.sh` for a complete scripted walkthrough.
