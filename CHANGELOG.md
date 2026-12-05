# Changelog

All notable changes to NexusHub are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- The release workflow now installs and imports both built wheels in a clean
  environment and checks the API gateway routes; API CI runs the same
  distribution smoke test when either package or the release workflow changes.

### Security

- Document the unauthenticated first-key bootstrap boundary and the fact that
  explicit per-agent provider credentials are stored in the database (masked
  in API responses, not encrypted at rest).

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

[0.2.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.2.0
[0.1.0]: https://github.com/Abolfazlrwm/NexusHub/releases/tag/v0.1.0
