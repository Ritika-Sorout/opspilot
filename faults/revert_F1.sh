#!/usr/bin/env bash
# F1 — revert: delete the fill file and verify orders succeed again.
FAULT_ID=F1
. "$(dirname "$0")/common.sh"
require_injected

DB_CONTAINER="$(container_id db)"
run docker exec "$DB_CONTAINER" rm -f /var/lib/postgresql/data/fault-f1-fill
mark_reverted
if [ "$DRY_RUN" = "1" ]; then
    echo "verify: place an order (expect 200)"
    exit 0
fi
sleep 2
echo "order HTTP status after revert: $(order_status) (expect 200)"
