#!/usr/bin/env bash
# F8 — revert: remove the netem rule, drop the NET_ADMIN override,
# restart inventory, and verify latency is back to normal.
FAULT_ID=F8
. "$(dirname "$0")/common.sh"
require_injected

run dc exec inventory tc qdisc del dev eth0 root 2>/dev/null || true
run rm -f "$SCRIPT_DIR/F8/docker-compose.f8.yml"
if [ "$DRY_RUN" = "1" ]; then
    run docker compose -f "$WEEK1_DIR/docker-compose.yml" up -d inventory
    mark_reverted
    echo "verify: time an order (expect fast, <1 s)"
    exit 0
fi
dc up -d inventory
mark_reverted
sleep 3
curl -s -o /dev/null -w "order HTTP %{http_code} in %{time_total}s (expect fast)\n" \
    -X POST localhost:8000/order -H 'Content-Type: application/json' \
    -d '{"item":"widget","qty":1,"amount":9.99}' --max-time 15 || true
