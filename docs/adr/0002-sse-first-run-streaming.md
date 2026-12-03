# ADR-0002 — Stream runs over SSE, mirroring runtime events

- **Date:** 2026-11-20
- **Status:** Accepted

## Context

Agent runs take seconds to minutes and the dashboard needs to show
progress as it happens — token deltas, tool calls. The runtime already
emits typed, ordered events (`run_started`, `iteration_started`,
`text_delta`, `tool_call_started`, `tool_call_finished`, `run_finished`).
The gateway had to decide how to expose them: WebSockets, chunked JSON
lines, or Server-Sent Events.

## Decision

`POST /agents/{agent_id}/runs/stream` answers `text/event-stream` and
forwards the runtime's events as `event: <type>` + one JSON `data:` line,
with one gateway-specific terminal event, `run_failed`, for mid-run
errors. No WebSockets for now: the channel is one-way, proxies and
HTTP/2 handle SSE natively, EventSource reconnection comes for free, and
uvicorn streams it without extra machinery. The stream also records tool
steps and usage on the run record as they happen, so a client that
disconnects still finds the run's history in `GET /runs/{run_id}`.

## Consequences

- Clients parse frames with an EventSource or any HTTP client that can
  read a chunked response — no socket library, no handshake.
- The event vocabulary is the runtime's, not a gateway invention: one
  mapping, one place to keep in sync.
- If a bidirectional need appears later (interactive tool approval, for
  example), that becomes a separate decision; streaming itself stays SSE.
