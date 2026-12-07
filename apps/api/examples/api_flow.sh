#!/usr/bin/env bash
# End-to-end API walkthrough against a running gateway.
#
#   export OPENAI_API_KEY=sk-...      # runs need a real provider; see README
#   nexushub-api serve --port 8000 &  # or: docker compose up -d
#   export NX_KEY="$(nexushub-api create-key demo)"   # or docker compose exec ...
#   bash apps/api/examples/api_flow.sh
#
# Without NX_KEY the script tries the HTTP bootstrap, which only works on a
# gateway that has never issued a key (and is disabled in docker compose).
# It creates an agent, opens a session, runs one synchronous and one
# streaming request, then reads the run history and the statistics. It is
# safe to re-run: the agent name carries a timestamp.
set -euo pipefail

BASE="${NEXUS_BASE_URL:-http://127.0.0.1:8000}"
STAMP="$(date +%s)"

if [ -n "${NX_KEY:-}" ]; then
  KEY="$NX_KEY"
else
  echo "== bootstrap key (NX_KEY not set) =="
  if ! KEY_JSON=$(curl -fsS -X POST "$BASE/v1/api-keys" -H 'Content-Type: application/json' -d '{"name": "demo"}'); then
    echo "bootstrap refused: mint a key with 'nexushub-api create-key demo' and export NX_KEY" >&2
    exit 1
  fi
  KEY=$(echo "$KEY_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["key"])')
fi
AUTH="Authorization: Bearer $KEY"
echo "key prefix: ${KEY:0:11}..."

echo "== create agent =="
AGENT_JSON=$(curl -fsS -X POST "$BASE/v1/agents" -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"name\": \"demo-agent-$STAMP\", \"system_prompt\": \"You are terse.\", \"model\": \"gpt-4o-mini\"}")
AGENT_ID=$(echo "$AGENT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "agent: $AGENT_ID"

echo "== open session =="
SESSION_JSON=$(curl -fsS -X POST "$BASE/v1/agents/$AGENT_ID/sessions" -H "$AUTH" -H 'Content-Type: application/json' -d '{}')
SESSION_ID=$(echo "$SESSION_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "session: $SESSION_ID"

echo "== synchronous run =="
curl -fsS -X POST "$BASE/v1/agents/$AGENT_ID/runs" -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"input\": \"Give me one fact about octopuses.\", \"session_id\": \"$SESSION_ID\"}" | python3 -m json.tool

echo "== streaming run (SSE; the stored run id arrives in X-Run-Id) =="
curl -fsS -N -D - -X POST "$BASE/v1/agents/$AGENT_ID/runs/stream" -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"input\": \"And one about axolotls?\", \"session_id\": \"$SESSION_ID\"}"

echo
echo "== stored transcript =="
curl -fsS "$BASE/v1/sessions/$SESSION_ID/messages" -H "$AUTH" | python3 -m json.tool

echo "== newest runs of this agent =="
curl -fsS "$BASE/v1/runs?agent_id=$AGENT_ID&order=desc&limit=5" -H "$AUTH" | python3 -m json.tool

echo "== statistics for this agent =="
curl -fsS "$BASE/v1/stats?agent_id=$AGENT_ID" -H "$AUTH" | python3 -m json.tool
