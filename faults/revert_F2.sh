#!/usr/bin/env bash
# F2 — revert: kill the busy-loop and verify latency recovers.
FAULT_ID=F2
. "$(dirname "$0")/common.sh"
require_injected

run dc exec inventory sh -c "'kill \$(cat /tmp/opspilot-f2.pid) 2>/dev/null; rm -f /tmp/opspilot-f2.pid'"
mark_reverted
if [ "$DRY_RUN" = "1" ]; then
    echo "verify: docker stats --no-stream inventory (CPU back to idle); place an order (expect 200, fast)"
    exit 0
fi
sleep 2
dc exec inventory sh -c 'cat /proc/loadavg'
echo "order HTTP status after revert: $(order_status) (expect 200)"
