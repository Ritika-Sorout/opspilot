#!/usr/bin/env bash
# F6 — revert: kill the port blocker, restart the gateway, verify /health.
FAULT_ID=F6
. "$(dirname "$0")/common.sh"
require_injected

PID_FILE="$RUNS_DIR/F6-blocker.pid"
if [ "$DRY_RUN" = "1" ]; then
    echo "+ kill \$(cat $PID_FILE); rm -f $PID_FILE"
    run docker compose up -d gateway
    mark_reverted
    echo "verify: curl localhost:8000/health (expect ok)"
    exit 0
fi

if [ -f "$PID_FILE" ]; then
    kill "$(cat "$PID_FILE")" 2>/dev/null || true
    rm -f "$PID_FILE"
fi
dc up -d gateway
mark_reverted
sleep 3
curl -s --max-time 5 localhost:8000/health || echo "gateway /health did not answer yet — check docker compose ps gateway"
