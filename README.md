> [!WARNING]
> **Status: Alpha — under active development, not production-ready.**
> **Shipped on `main`:** the `nexusagent` runtime (tool calling, memory, streaming, tracing, provider retries) · built-in tools · FastAPI gateway (agent CRUD, SSE chat, API-key auth, rate limits, run analytics, Prometheus metrics, JSON logs) · runs & per-step traces · versioned schema migrations · Docker image + docker compose for the gateway (SQLite or PostgreSQL).
> **Roadmap — does not exist on `main` yet:** RAG pipeline (pgvector) · Redis + arq job queue · eval engine · Next.js dashboard.
> The architecture diagram below shows the *target* platform; every unchecked box in [Status & roadmap](#status--roadmap) is not implemented yet. Do not deploy this as a finished product.

<div align="center">

# NexusHub

<p align="center"><img src="assets/banner.png" alt="nexushub banner" width="100%"></p>

**Self-hosted AI agent platform — build, run, trace.**

Powered by the [nexusagent](packages/nexusagent) runtime · the FastAPI gateway is live — Next.js dashboard, pgvector RAG and the Redis queue are on the [roadmap](#status--roadmap)

<p align="center"><img src="assets/architecture.png" alt="nexushub architecture" width="88%"></p>

[![engine-ci](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/engine-ci.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/engine-ci.yml)
[![api-ci](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/api-ci.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/api-ci.yml)
[![codeql](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/codeql.yml/badge.svg)](https://github.com/Abolfazlrwm/NexusHub/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/NexusHub?sort=semver)](https://github.com/Abolfazlrwm/NexusHub/releases)
[![Container](https://img.shields.io/badge/ghcr.io-nexushub--api-2496ED?logo=docker&logoColor=white)](https://github.com/Abolfazlrwm/NexusHub/pkgs/container/nexushub-api)
[![Coverage ≥ 90%](https://img.shields.io/badge/coverage-%E2%89%A5%2090%25%20enforced-brightgreen.svg)](CONTRIBUTING.md#pull-requests)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](packages/nexusagent/pyproject.toml)
[![Code style: ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

English · [فارسی](README.fa.md)

</div>

---

**Start with the right package.** This workspace contains its own
[`nexusagent` distribution](packages/nexusagent/pyproject.toml). The
[FastAPI gateway](apps/api/pyproject.toml) declares the compatible version range.
Use the local editable install in the quickstart, in a separate environment.
The [standalone `nexusagent-runtime`](https://github.com/Abolfazlrwm/nexusagent)
shares the Python import name, not the distribution name. Do not install
both in the same environment or assume they are interchangeable.

**Match a dashboard number to its runs.** Use the same `since` and `until`
on `/v1/stats` and `/v1/runs`. The [two-hour example](apps/api/README.md#compare-the-same-run-window)
shows how to include the first instant, exclude the last, and compare adjacent windows
without counting a run twice.

## What is NexusHub?

NexusHub is an open-source, **self-hosted platform for building, running and managing AI agents** — think Dify or LangSmith, but lighter, simpler, and entirely on your own infrastructure.

It is built on one core idea: **you cannot ship an agent you cannot measure.** Every run is traced — every model call, tool call, token count and latency — and the eval engine (YAML datasets, LLM-as-judge scoring, version comparison) is the next milestone.

| Common pain | NexusHub answer |
| --- | --- |
| Cloud agent platforms send your data outside the company | Self-hosted by design — everything runs on your own server; `docker compose up` starts the gateway today |
| Most open-source agent tools have no eval story | Tracing-first runtime today — synchronous runs store the full per-step trace; streamed runs record tool steps and usage — and the eval engine is the next milestone |
| One tool for RAG, another for eval, another for tracing | One platform on one runtime: traces and observability today, RAG and evals landing on the same core |

## Architecture

```text
                    ┌─────────────────────────┐
                    │   Dashboard (Next.js)   │
                    │ builder · chat · traces │
                    └────────────┬────────────┘
                                 │ REST + SSE
                    ┌────────────▼────────────┐
                    │   API Gateway (FastAPI) │
                    │  API-key auth · OpenAPI │
                    └──┬─────────┬─────────┬──┘
                       │         │         │
        ┌──────────────▼──┐  ┌───▼─────────┴───┐
        │  Agent Runtime  │  │    Job Queue    │
        │  (nexusagent)   │  │  (Redis + arq)  │
        │  tool calling · │  └───┬─────────────┘
        │  memory · stream│      │
        └──────┬──────────┘      │
               │                 │
        ┌──────▼─────────────────▼───────┐
        │ RAG pipeline: upload → chunk → │
        │ embed → pgvector → retrieval   │
        └──────────────┬─────────────────┘
        ┌──────────────▼─────────────────┐
        │ Eval engine: YAML datasets →   │
        │ parallel runs → scoring →      │
        │ comparison reports             │
        └──────────────┬─────────────────┘
        ┌──────────────▼─────────────────┐
        │ PostgreSQL + pgvector          │
        │ agents · runs · documents ·    │
        │ evals · api keys               │
        └────────────────────────────────┘
```

See [docs/architecture.md](docs/architecture.md) for the full component and data-flow design.

## Repository layout

```text
NexusHub/
├── packages/
│   └── nexusagent/      # The agent runtime engine (standalone Python package)
├── apps/
│   ├── api/             # FastAPI gateway   (shipped)
│   └── dashboard/       # Next.js dashboard  (upcoming milestone)
├── docs/                # Architecture and design documents
├── deploy/              # Container entrypoint
├── Dockerfile           # Gateway image (non-root, healthchecked)
├── docker-compose.yml   # One-command self-hosting of the gateway (+ docker-compose.postgres.yml)
└── Makefile             # Dev tasks (lint / typecheck / test)
```

Paths marked *(upcoming milestone)* do not exist on `main` yet — they land together with their milestone.

The engine is a standalone, publishable package that the platform consumes: the runtime works on its own, and the platform turns it into a product.

## Status & roadmap

NexusHub is under active development. Work lands on feature branches and is merged into `main` milestone by milestone.

- [x] **nexusagent runtime** — types, tool calling, memory, streaming, tracing
- [x] **Built-in tools** — calculator, datetime, uuid
- [x] **FastAPI gateway** — agent CRUD, chat with SSE streaming, API-key auth
- [x] **Runs & traces** — full run history; synchronous and streamed runs store the complete per-step model/tool trace
- [x] **Run analytics** — `/v1/stats`: outcomes, error rate, tokens, latency p50/p95
- [x] **Production hardening** — Alembic migrations, per-key rate limits, provider retries, run time budgets, body size limits, request ids, readiness probe, operator CLI
- [x] **Observability** — Prometheus metrics, structured JSON logs, committed OpenAPI contract
- [x] **Self-hosting the gateway** — Docker image and docker compose (SQLite or PostgreSQL)
- [ ] **RAG pipeline** — document ingestion, embeddings, pgvector retrieval
- [ ] **Job queue** — Redis + arq async workers
- [ ] **Eval engine** — YAML datasets, parallel runs, scoring, comparison
- [ ] **Next.js dashboard** — agent builder, playground, trace viewer, eval reports
- [ ] **Full-stack compose** — worker, pgvector and dashboard join the compose file as they land

## Getting started — self-host the gateway

```bash
git clone https://github.com/Abolfazlrwm/NexusHub.git
cd NexusHub
docker compose up -d --build                        # gateway on http://localhost:8000
docker compose exec api nexushub-api create-key admin  # prints your API key once
```

```bash
export NX_KEY=nx_...                                # the key printed above
curl -s -X POST localhost:8000/v1/agents -H "Authorization: Bearer $NX_KEY" \
  -H "Content-Type: application/json" \
  -d '{"name": "helper", "model": "gpt-4o-mini", "system_prompt": "Be precise."}'
```

Set `OPENAI_API_KEY` (and optionally `OPENAI_BASE_URL` for OpenRouter, vLLM or
Ollama) in a `.env` file next to `docker-compose.yml`. PostgreSQL, every setting
and the full endpoint list are in the [gateway README](apps/api/README.md).

## Getting started — the engine

`nexusagent` talks to **any OpenAI-compatible endpoint**: OpenAI, OpenRouter,
vLLM, LM Studio, or a local Ollama.

```bash
git clone https://github.com/Abolfazlrwm/NexusHub.git
cd NexusHub
pip install -e "packages/nexusagent[dev]"
```

```python
import asyncio

from nexusagent import Agent, AgentConfig, OpenAICompatProvider


async def main() -> None:
    provider = OpenAICompatProvider(
        model="gpt-4o-mini",                    # or "qwen2.5" via Ollama
        api_key="sk-...",                       # "ollama" for local models
        base_url="https://api.openai.com/v1",   # or "http://localhost:11434/v1"
    )
    agent = Agent(
        config=AgentConfig(system_prompt="You are a precise assistant."),
        provider=provider,
    )
    result = await agent.run("What is 37 * 142? Use the calculator.")
    print(result.output)              # final answer
    print(result.usage.total_tokens)  # token accounting
    print(result.trace.model_dump())  # every model call & tool call


asyncio.run(main())
```

## Documentation

- [Docs site](https://nexushub-docs.vercel.app) — overview, quickstart, architecture, API reference (source in [docs-site/](docs-site/), hosted on Vercel)
- [Architecture overview](docs/architecture.md)
- [nexusagent engine docs](packages/nexusagent/README.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md)
for the development setup, branch naming and commit conventions.

## License

[MIT](LICENSE) © 2026 Abolfazlrwm
