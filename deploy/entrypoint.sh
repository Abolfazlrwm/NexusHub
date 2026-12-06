#!/bin/sh
# Container entrypoint for the NexusHub gateway.
#
#   (no args) | serve [extra uvicorn-cli args]  -> migrate once, then serve
#   create-key NAME | list-keys | revoke-key ID | migrate [--check]
#                                               -> run that CLI command
set -eu

if [ "$#" -eq 0 ] || [ "$1" = "serve" ]; then
  [ "$#" -gt 0 ] && shift
  # Migrate exactly once, before any worker starts (workers run with
  # NEXUS_AUTO_MIGRATE=false so they never race each other).
  nexushub-api migrate
  exec nexushub-api serve --host 0.0.0.0 --port "${PORT:-8000}" --workers "${NEXUS_WORKERS:-1}" "$@"
fi

exec nexushub-api "$@"
