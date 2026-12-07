#!/usr/bin/env bash
# F7 — revert: drop the override file, restart orders with the real
# DATABASE_URL, and verify orders succeed again.
FAULT_ID=F7
. "$(dirname "$0")/common.sh"
require_injected

run rm -f "$SCRIPT_DIR/F7/docker-compose.f7.yml"
if [ "$DRY_RUN" = "1" ]; then
    run docker compose -f "$WEEK1_DIR/docker-compose.yml" up -d orders
    mark_reverted
    echo "verify: place an order (expect 200)"
    exit 0
fi
dc up -d orders
mark_reverted
sleep 3
echo "order HTTP status after revert: $(order_status) (expect 200)"
