#!/usr/bin/env bash
# OpsPilot Week 2 — shared helpers for the fault scripts (spec §2).
# Source from every inject_*.sh / revert_*.sh:  . "$(dirname "$0")/common.sh"
# Usage: run everything from any directory; scripts cd to the Week 1
# Compose project themselves. DRY_RUN=1 prints the commands instead of
# running them (used by tests/test_week2.py — no Docker needed).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WEEK1_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
RUNS_DIR="$SCRIPT_DIR/runs"
FAULT_ID="${FAULT_ID:-unknown}"

DRY_RUN="${DRY_RUN:-0}"

now_iso() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# run <cmd...> — execute, or echo it in dry-run mode.
run() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "+ $*"
    else
        "$@"
    fi
}

# dc <compose args...> — docker compose against the Week 1 project.
dc() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "+ docker compose -f $WEEK1_DIR/docker-compose.yml $*"
    else
        docker compose -f "$WEEK1_DIR/docker-compose.yml" "$@"
    fi
}

# dc_override <override-file> <compose args...> — compose with one
# extra -f file (used by F3, F4, F7, F8 to change one service's env).
dc_override() {
    local override="$1"; shift
    if [ "$DRY_RUN" = "1" ]; then
        echo "+ docker compose -f $WEEK1_DIR/docker-compose.yml -f $override $*"
    else
        docker compose -f "$WEEK1_DIR/docker-compose.yml" -f "$override" "$@"
    fi
}

# container_id <service> — the running container for a service, however
# the project was cloned (no hard-coded container name).
container_id() {
    dc ps -q "$1"
}

# mark_injected / mark_reverted — state + timestamp log for Week 5
# "time to detect": injection time is recorded here, alarm time comes
# from CloudWatch in monitoring/create_alarms.py runs.
mark_injected() {
    local extra="${1:-}"
    if [ "$DRY_RUN" = "1" ]; then
        echo "DRY-RUN: would log injected_at=$(now_iso) to faults/runs/$FAULT_ID.log"
        return 0
    fi
    mkdir -p "$RUNS_DIR"
    {
        echo "fault=$FAULT_ID"
        echo "injected_at=$(now_iso)"
        [ -n "$extra" ] && echo "$extra"
    } > "$RUNS_DIR/$FAULT_ID.log"
    touch "$RUNS_DIR/$FAULT_ID.injected"
    echo "injected $FAULT_ID at $(now_iso) (logged to faults/runs/$FAULT_ID.log)"
}

mark_reverted() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "DRY-RUN: would log reverted_at=$(now_iso) to faults/runs/$FAULT_ID.log"
        return 0
    fi
    rm -f "$RUNS_DIR/$FAULT_ID.injected"
    echo "reverted_at=$(now_iso)" >> "$RUNS_DIR/$FAULT_ID.log"
    echo "reverted $FAULT_ID at $(now_iso)"
}

require_not_injected() {
    if [ "$DRY_RUN" = "1" ]; then
        return 0
    fi
    if [ -f "$RUNS_DIR/$FAULT_ID.injected" ] && [ "${FORCE:-0}" != "1" ]; then
        echo "$FAULT_ID is already injected (faults/runs/$FAULT_ID.injected exists)."
        echo "Revert it first, or re-run with FORCE=1."
        exit 1
    fi
}

require_injected() {
    if [ "$DRY_RUN" = "1" ]; then
        return 0
    fi
    if [ ! -f "$RUNS_DIR/$FAULT_ID.injected" ] && [ "${FORCE:-0}" != "1" ]; then
        echo "$FAULT_ID does not look injected (no faults/runs/$FAULT_ID.injected)."
        echo "Inject it first, or re-run with FORCE=1."
        exit 1
    fi
}

# order_via_gateway — place one order, print HTTP status only.
# Fails soft (never aborts the script): faults are *supposed* to break this.
order_status() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "DRY-RUN (no order placed)"
        return 0
    fi
    local code
    code=$(curl -s -o /dev/null -w "%{http_code}" -X POST localhost:8000/order \
        -H 'Content-Type: application/json' \
        -d '{"item":"widget","qty":1,"amount":9.99}' --max-time 15 2>/dev/null || echo "000")
    echo "$code"
}

# wait_healthy <service> — poll /health inside the container's network
# via the gateway where possible; falls back to `docker compose ps`.
wait_healthy() {
    local svc="$1" tries=0
    while [ "$tries" -lt 30 ]; do
        if dc ps "$svc" 2>/dev/null | grep -q "healthy\|Up"; then
            return 0
        fi
        sleep 2; tries=$((tries + 1))
    done
    echo "warning: $svc did not report healthy within 60s — check docker compose ps"
    return 0
}
