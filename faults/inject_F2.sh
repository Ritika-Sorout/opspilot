#!/usr/bin/env bash
# F2 — CPU hog (spec §2): a busy-loop inside the inventory container.
# Expected symptom: latency spike across the whole chain (gateway ->
# orders -> inventory). Uses python3 (already in the image); no
# stress-ng install needed. Revert with ./revert_F2.sh.
FAULT_ID=F2
. "$(dirname "$0")/common.sh"
require_not_injected

if [ "$DRY_RUN" = "1" ]; then
    run docker compose exec -d inventory sh -c "'echo \$\$ > /tmp/opspilot-f2.pid; exec python3 -c \"while True: pass\"'"
    mark_injected "burner=python3 busy-loop in inventory"
    echo "verify: docker stats --no-stream inventory (expect ~100% CPU); place an order and note latency_ms in the logs"
    exit 0
fi

dc exec -d inventory sh -c 'echo $$ > /tmp/opspilot-f2.pid; exec python3 -c "while True: pass"'
mark_injected "burner=python3 busy-loop in inventory"
sleep 3
echo "verify:"
dc exec inventory sh -c 'cat /proc/loadavg'
echo "order HTTP status: $(order_status) (expect 200, but slow — check latency_ms)"
echo "signature to check:"
echo "  docker stats --no-stream inventory   # expect ~100% CPU on one core"
echo "  docker compose -f $WEEK1_DIR/docker-compose.yml logs | grep order_request_completed"
