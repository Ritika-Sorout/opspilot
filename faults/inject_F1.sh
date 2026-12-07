#!/usr/bin/env bash
# F1 — Disk full (spec §2): fallocate a large file on the DB volume.
# Expected symptom: write errors in inventory and orders.
# Safety: fills only to 256 MB free, capped at 4 GB, and refuses when
# less than 1 GB is free. Test instance only — never run on a host
# that holds real data. Revert with ./revert_F1.sh.
FAULT_ID=F1
. "$(dirname "$0")/common.sh"
require_not_injected

DB_CONTAINER="$(container_id db)"
echo "db container: $DB_CONTAINER"

if [ "$DRY_RUN" = "1" ]; then
    run docker exec "$DB_CONTAINER" df -k /var/lib/postgresql/data
    run docker exec "$DB_CONTAINER" sh -c "'fallocate -l <free-256M>K /var/lib/postgresql/data/fault-f1-fill || dd if=/dev/zero of=/var/lib/postgresql/data/fault-f1-fill bs=1M count=<mb>'"
    mark_injected "fill_kb=DRY-RUN"
    echo "verify: place an order (expect non-200) and grep reserve_failed in inventory logs"
    exit 0
fi

FREE_KB="$(docker exec "$DB_CONTAINER" df -k /var/lib/postgresql/data \
    | awk 'NR==2 {print $4}')"
echo "free on DB volume: ${FREE_KB} KB"
if [ "$FREE_KB" -lt 1048576 ]; then
    echo "refusing: less than 1 GB free — disk is already too full to fault safely"
    exit 1
fi
FILL_KB=$((FREE_KB - 262144))
[ "$FILL_KB" -gt 4194304 ] && FILL_KB=4194304
FILL_MB=$((FILL_KB / 1024))
echo "filling ${FILL_MB} MB (leaving ~256 MB free)..."
docker exec "$DB_CONTAINER" sh -c \
    "fallocate -l ${FILL_KB}K /var/lib/postgresql/data/fault-f1-fill 2>/dev/null \
     || dd if=/dev/zero of=/var/lib/postgresql/data/fault-f1-fill bs=1M count=${FILL_MB} status=none"
mark_injected "fill_kb=$FILL_KB"

echo "verify: placing one order (expect non-200)..."
sleep 2
echo "order HTTP status: $(order_status)"
echo "signature to check:"
echo "  docker compose -f $WEEK1_DIR/docker-compose.yml logs inventory | grep reserve_failed"
echo "  docker compose -f $WEEK1_DIR/docker-compose.yml logs db | grep -i 'no space left'"
