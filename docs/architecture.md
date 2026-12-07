# NexusHub Architecture

This document describes the target architecture of NexusHub, the boundaries
between its components, and the reasoning behind the key decisions. It is
written up-front and evolves with the codebase: when a component lands, its
section is updated to reflect what was actually built.

## Goals

1. **Self-hosted, one command.** `docker compose up` starts the full stack —
   no cloud account, no data leaving the machine.
2. **Eval-first.** An agent is only shippable if you can measure it. Datasets,
   parallel eval runs, scoring and version comparison are core features, not
   extras.
3. **Full observability.** Every run is recorded: every model call, tool call,
   token count, latency and error. Debugging an agent without a trace is
   guesswork.
4. **Small core, thin platform.** The runtime (`nexusagent`) is a standalone
   package with zero platform dependencies; the platform is a service layer
   around it.

## Non-goals

- Re-implementing LangChain-scale abstractions: the runtime stays small and
  focused on the agentic loop.
- Multi-tenant SaaS concerns (billing, orgs, quotas beyond basic rate limits).
- Training or fine-tuning of models.

## Components

| Component | Tech | Responsibility |
| --- | --- | --- |
| Dashboard | Next.js | Agent builder, chat playground, run/trace viewer, eval reports, API keys |
| API Gateway | FastAPI | REST + SSE, validation, API-key auth, auto OpenAPI docs |
| Agent Runtime | `nexusagent` | The agentic loop: model calls, tool calling, memory, streaming, tracing |
| RAG Pipeline | FastAPI service + pgvector | upload → chunk → embed → store → retrieve as a tool |
| Job Queue | Redis + arq | Async execution of long agent runs and eval jobs |
| Eval Engine | worker-side service | YAML datasets → parallel runs → scoring → comparison report |
| Storage | PostgreSQL + pgvector | agents, runs (with traces), documents/chunks, eval results, API keys |

## Data flows

### 1. Streaming chat run

```text
Dashboard ──POST /v1/agents/{id}/runs/stream──► Gateway ──► nexusagent Agent
       ◄────────────SSE events─────────────────────┘
events: run_started · iteration_started · text_delta ·
        tool_call_started · tool_call_finished · run_finished
```

Each run is persisted with its outcome and trace: the synchronous endpoint
records the full per-step trace (model calls with usage, latency, finish
reason; tool calls with arguments, output, errors), while streamed runs
record tool steps and usage today.

### 2. Document ingestion (RAG)

```text
upload ─► extract text ─► chunk (size + overlap) ─► embedding
       ─► pgvector ─► retrieval tool exposed to agents
```

Retrieval is just another tool from the runtime's point of view — the agent
decides when to consult the knowledge base.

### 3. Eval run

```text
YAML dataset (cases: input + expected) 
   ─► enqueue on Redis ─► arq worker: run agent per case in parallel
   ─► score (exact/contains + LLM-as-judge)
   ─► aggregate: accuracy · latency p50/p95 · token cost
   ─► compare report vs. a previous eval run (e.g. prompt A vs. prompt B)
```

## Storage model (sketch)

The gateway milestone already stores most of this on SQLite/Postgres:

- `agents` — name, model, provider, system prompt, temperature, provider
  config (secrets masked on read)
- `sessions` / `messages` — conversation threads and the stored transcript
- `runs` — agent id, input, output, finish reason, usage totals, trace
  JSON, status, timings
- `api_keys` — hashed keys, prefixes, revocation, last-seen timestamps
- `documents` / `chunks` (planned) — source file metadata; chunks with
  embedding vectors
- `eval_datasets` / `eval_runs` / `eval_case_results` (planned) — dataset
  YAML, run parameters, per-case scores and aggregates

## Key decisions

- **A custom runtime instead of an existing framework.** The platform's value
  is the product layer (eval, traces, UX). Owning a small runtime keeps the
  loop debuggable, dependency-light, and makes tracing a first-class citizen
  rather than a patched-in callback.
- **OpenAI-compatible providers only (for now).** One wire format covers
  OpenAI, OpenRouter, vLLM, LM Studio and Ollama — which is exactly the
  self-hosted audience. A provider abstraction exists, so multi-vendor
  support is additive work.
- **Postgres + pgvector instead of a separate vector DB.** One storage engine
  for relational data and vectors; fewer moving parts; `docker compose` stays
  simple.
- **Redis + arq for async jobs.** Eval runs and long agent runs must not block
  HTTP workers. arq is async-native, small, and has no codegen ceremony.
- **Soft tool failures.** A failing tool returns an error message *to the
  model* instead of crashing the run — the agent can apologize, retry, or
  route around the failure. Crashes are reserved for infrastructure errors
  (auth, connectivity, budget).

## Gateway implementation notes (v0.3)

The shipped gateway keeps the HTTP layer deliberately thin over the runtime:

- **The run contract.** Creating a run always succeeds (201) while the agent
  and session exist; the *outcome lives on the run resource*. A provider
  outage records `status="failed"` with the engine's error message instead
  of returning a transient 5xx — clients get a durable record of what
  happened.
- **Sessions are the storage side of conversations.** The engine re-seeds its
  system prompt on every run; the database stores only the real exchange
  (`user` / `assistant` / `tool` messages). Each run in a session replays the
  stored transcript into the agent's memory before executing, and the
  in-run memory is unbounded — the database is the source of truth, so
  nothing is trimmed between storage and replay.
- **SSE passthrough.** The stream endpoint forwards the engine's event
  protocol verbatim (`run_started`, `iteration_started`, `text_delta`,
  `tool_call_started/finished`, `run_finished`) and adds `run_failed` for
  upstream errors. It seeds the same stored history the synchronous path
  replays, so both paths persist the exchange into the session. The run row
  (transcript, usage and full trace) is committed *before* `run_finished`
  is sent, the stored run id travels in `X-Run-Id`, and a disconnecting
  client leaves a `failed` run behind — never an orphaned `running` one.
- **One error envelope.** Every error answers
  `{"error": {"code", "message"}}`. Engine failures map to `502 upstream_error`
  (the provider is the problem, not the caller); configuration mistakes map
  to `500 config_error`.
- **Key bootstrap.** While no key has ever been issued, the first key can
  be created without credentials (switchable off with
  `NEXUS_ALLOW_KEY_BOOTSTRAP=false`; the CLI mints keys directly). Revoked
  keys still count, so revocation never re-opens the window, and the last
  active key cannot be revoked over HTTP. Only SHA-256 hashes are stored;
  the plaintext is returned exactly once. See ADR-0003.
- **Schema evolution.** Alembic migrations ship inside the package and run
  at start-up (or once via `nexushub-api migrate` for multi-worker
  deployments). v0.2 databases are stamped at the baseline revision and
  upgraded in place.
- **Back-pressure.** Per-key token buckets limit all authenticated requests
  and, more strictly, run creation; the engine provider retries transient
  upstream failures with bounded, jittered backoff and honours
  `Retry-After`.
- **Operability.** Every response carries `X-Request-ID` (also in error
  envelopes and the access log); `/readyz` checks the database; the
  container runs as a non-root user with a healthcheck. Opt-in Prometheus
  metrics label HTTP series by route template (taken from the OpenAPI
  schema, so ids never become labels); `nexushub-api serve` can log JSON
  lines.
- **Bounded work.** Request bodies are capped before parsing, and every run
  has a wall-clock budget enforced by the engine
  (`AgentConfig.max_run_seconds`) across provider streaming and tool
  execution, so no request can hold a worker indefinitely.
- **Contract discipline.** The OpenAPI document is committed
  (`docs-site/openapi.json`) and checked in CI, and framework-level errors
  (404, 405, 413) use the same error envelope as the application's own.

## Security notes

- API keys are stored hashed; the plaintext key is shown exactly once at
  creation.
- Provider credentials come from environment variables by default; storing
  an `api_key` in an agent's `provider_config` is supported and masked
  (4-char tail) in every read response. The environment key is only sent
  to its own endpoint, never to an agent-chosen `base_url`.
- Model-controlled tool input is bounded: the calculator caps integer
  growth before computing, so a short expression cannot stall the event
  loop.
- CORS is never credentialed (auth is a bearer header), so a wildcard
  origin cannot be abused for credentialed cross-site calls.
- The gateway is the only component exposed to end users; the worker and
  database are internal to the compose network.
