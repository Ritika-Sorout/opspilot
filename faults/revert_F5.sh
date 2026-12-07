#!/usr/bin/env bash
# F5 — revert: restart orders, which restores its /etc/hosts from
# Docker, then verify orders succeed again.
FAULT_ID=F5
. "$(dirname "$0")/common.sh"
require_injected

run dc restart orders
mark_reverted
if [ "$DRY_RUN" = "1" ]; then
    echo "verify: getent hosts payments inside orders (expect the real container IP); place an order (expect 200)"
    exit 0
fi
sleep 3
dc exec orders getent hosts payments || true
echo "order HTTP status after revert: $(order_status) (expect 200)"
