#!/usr/bin/env bash
# F4 — revert: drop the override file and restart inventory (which
# closes every leaked connection), then verify orders succeed again.
FAULT_ID=F4
. "$(dirname "$0")/common.sh"
require_injected

run rm -f "$SCRIPT_DIR/F4/docker-compose.f4.yml"
if [ "$DRY_RUN" = "1" ]; then
    run docker compose -f "$WEEK1_DIR/docker-compose.yml" up -d inventory
    mark_reverted
    echo "verify: place an order (expect 200); pg_stat_activity count back to a handful"
    exit 0
fi
dc up -d inventory
mark_reverted
sleep 3
echo "order HTTP status after revert: $(order_status) (expect 200)"
