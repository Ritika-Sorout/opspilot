#!/usr/bin/env bash
# F6 — Port conflict (spec §2): occupy the gateway's host port (8000)
# before starting it, so the gateway fails to bind.
# Expected symptom: `docker compose up -d gateway` fails with
# "port is already allocated" and the gateway stays down (orders
# unreachable from outside). Revert with ./revert_F6.sh.
FAULT_ID=F6
. "$(dirname "$0")/common.sh"
require_not_injected

PID_FILE="$RUNS_DIR/F6-blocker.pid"
mkdir -p "$RUNS_DIR"

if [ "$DRY_RUN" = "1" ]; then
    run docker compose stop gateway
    echo "+ python3 -m http.server 8000 --bind 0.0.0.0 (blocker, pid -> $PID_FILE)"
    run docker compose up -d gateway
    echo "(expected: up fails with 'port is already allocated')"
    mark_injected "blocker=host python http.server on :8000"
    echo "verify: curl localhost:8000/health fails; docker compose ps gateway shows no running gateway"
    exit 0
fi

dc stop gateway
python3 -m http.server 8000 --bind 0.0.0.0 \
    > "$RUNS_DIR/F6-blocker.log" 2>&1 &
echo $! > "$PID_FILE"
sleep 1
if curl -s -o /dev/null -w "%{http_code}" --max-time 3 localhost:8000/ | grep -q .; then
    echo "blocker is listening on :8000"
else
    echo "blocker did not start on :8000 — aborting (gateway still stopped; run ./revert_F6.sh)"
    exit 1
fi
echo "starting gateway (expect failure: port already allocated)..."
if dc up -d gateway 2>&1 | tee "$RUNS_DIR/F6-up-output.log" | grep -qi "already allocated"; then
    mark_injected "blocker=host python http.server on :8000"
    echo "confirmed: gateway failed to bind (port already allocated)"
else
    echo "warning: gateway start did not report 'already allocated' — read $RUNS_DIR/F6-up-output.log"
    mark_injected "blocker=host python http.server on :8000"
fi
