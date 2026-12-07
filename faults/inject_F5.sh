#!/usr/bin/env bash
# F5 — DNS failure (spec §2): break name resolution for payments.
# Docker Compose has no per-container "kill DNS" switch, so the fault
# is simulated the way it shows up in practice: the orders container's
# /etc/hosts is pointed at a blackhole IP (10.255.255.1) for the
# `payments` hostname, so orders can no longer reach payments and its
# httpx calls time out. Expected symptom: charge_failed in orders,
# gateway returns 502. Revert restarts orders (fresh /etc/hosts).
# Revert with ./revert_F5.sh.
FAULT_ID=F5
. "$(dirname "$0")/common.sh"
require_not_injected

if [ "$DRY_RUN" = "1" ]; then
    run docker compose exec orders sh -c "'echo \"10.255.255.1 payments\" >> /etc/hosts'"
    mark_injected "method=/etc/hosts payments -> 10.255.255.1 in orders"
    echo "verify: getent hosts payments inside orders (expect 10.255.255.1); place an order (expect 502, charge_failed in orders logs)"
    exit 0
fi

dc exec orders sh -c 'echo "10.255.255.1 payments" >> /etc/hosts'
mark_injected "method=/etc/hosts payments -> 10.255.255.1 in orders"
sleep 2
dc exec orders getent hosts payments || true
echo "order HTTP status: $(order_status) (expect 502)"
echo "signature to check:"
echo "  docker compose -f $WEEK1_DIR/docker-compose.yml logs orders | grep charge_failed"
