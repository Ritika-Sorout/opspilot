#!/usr/bin/env bash
# F3 — revert: drop the override file, restart payments without the
# flag, and verify orders succeed again.
FAULT_ID=F3
. "$(dirname "$0")/common.sh"
require_injected

run rm -f "$SCRIPT_DIR/F3/docker-compose.f3.yml"
if [ "$DRY_RUN" = "1" ]; then
    run docker compose -f "$WEEK1_DIR/docker-compose.yml" up -d payments
    mark_reverted
    echo "verify: place an order (expect 200); docker stats payments (memory back to baseline)"
    exit 0
fi
dc up -d payments
mark_reverted
sleep 3
echo "order HTTP status after revert: $(order_status) (expect 200)"
