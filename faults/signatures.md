# OpsPilot Week 2 — fault signatures

For each fault: what to look for in the logs and in the metrics, and
the exact commands to confirm it. Fill in the "observed" line from
the first live EC2 run — the signatures below are what the spec and
the Week 1 code predict; correct them if the live run differs. These
signatures become the Week 3 triage YAML rules.

## F1 — Disk full

- Logs: inventory `reserve_failed` with `No space left on device` /
  `could not extend file`; orders `reserve_failed`; Postgres logs
  `PANIC: could not write` / `No space left on device`.
- Metrics: disk free % → ~0 on the DB volume; error rate (5xx) → 100%.
- Confirm: `docker compose exec db df -h /var/lib/postgresql/data`
  (expect the fill file `fault-f1-fill` using the volume);
  `docker compose logs inventory | grep reserve_failed`.
- Observed: _fill in on first live run._

## F2 — CPU hog

- Logs: no error lines — the signature is latency: `latency_ms` on
  `order_request_completed` / `*_request_completed` lines climbs
  across gateway, orders and inventory; no single service errors.
- Metrics: inventory container CPU ~100% of one core
  (`docker stats`); host load average up; p95 latency alarm fires.
- Confirm: `docker stats --no-stream inventory`;
  `docker compose logs | grep order_request_completed | tail`.
- Observed: _fill in on first live run._

## F3 — Memory leak / OOM

- Logs: payments WARNING `fault_f3_memory_growth` with
  `leaked_mb_total` climbing; then the container stops/restarts —
  `docker compose ps payments` shows a fresh container, `docker
  compose logs payments` restarts from startup, `dmesg` on the host
  shows `Out of memory: Killed process` for the payments process.
- Metrics: payments memory (CloudWatch `mem_used_percent` /
  `docker stats`) climbing steadily toward 512 MB, then dropping to
  ~0 at the kill.
- Confirm: `docker compose logs payments | grep fault_f3_memory_growth`;
  `docker stats --no-stream payments`.
- Observed (local, no Docker): payments RSS grew ~10 MB per flagged
  `/charge` and `fault_f3_memory_growth` was logged — verified by
  `tests/test_week2.py`. OOM kill itself not yet observed live.

## F4 — DB connection exhaustion

- Logs: inventory WARNING `fault_f4_connection_leaked` with
  `leaked_connections` climbing; then ERROR `reserve_failed` with
  `too many clients already` (Postgres FATAL); orders `reserve_failed`;
  gateway 502s.
- Metrics: `pg_stat_activity` count → ~100; error rate climbs once
  the pool is exhausted.
- Confirm: `docker compose exec db psql -U opspilot -d opspilot -c
  'SELECT count(*) FROM pg_stat_activity;'`;
  `docker compose logs inventory | grep -E 'fault_f4_connection_leaked|too many clients already'`.
- Observed (local, no Docker): after ~100 leaked connections,
  `/reserve` returned 503 with `too many clients already`; restarting
  inventory closed the leaks and orders succeeded again — verified
  by `tests/test_week2.py`.

## F5 — DNS failure

- Logs: orders ERROR `charge_failed` with a connect/timeout error
  mentioning `payments` (e.g. `ConnectTimeout` / `Name or service
  not known` depending on the resolver path); payments logs go quiet
  — no `charge_received` lines at all, which is itself the tell:
  the downstream service is healthy, it is simply unreachable.
- Metrics: error rate on orders → 100% for the charge step; payments
  CPU/memory flat (it is idle, not broken).
- Confirm: `docker compose exec orders getent hosts payments`
  (expect `10.255.255.1`); `docker compose logs orders | grep charge_failed`.
- Observed: _fill in on first live run._

## F6 — Port conflict

- Logs: no app logs at all — the gateway never starts. The signal is
  in the Compose output: `Bind for 0.0.0.0:8000 failed: port is
  already allocated`, and `docker compose ps gateway` shows the
  service down while the other three are up.
- Metrics: gateway absent; error rate is not measurable from the app
  (nothing answers on :8000) — the CloudWatch host check is the
  alarm that fires.
- Confirm: `curl localhost:8000/health` (expect connection refused);
  `docker compose ps gateway`.
- Observed: _fill in on first live run._

## F7 — Bad config deploy

- Logs: orders fails at startup / on first DB call with
  `could not translate host name "db-wrong" to address` or
  `connection refused`; inventory and payments stay healthy, so the
  failure is isolated to orders' config, not the database.
- Metrics: orders error rate → 100%; db connections from orders → 0.
- Confirm: `docker compose logs orders | grep -iE 'could not translate|connection refused|db-wrong'`;
  `docker compose exec db psql -U opspilot -d opspilot -c 'SELECT
  application_name, count(*) FROM pg_stat_activity GROUP BY 1;'`
  (expect no orders connections).
- Observed: _fill in on first live run._

## F8 — Network latency / loss

- Logs: orders `charge_failed` / `reserve_failed` with timeouts on
  some requests (loss is random — expect intermittent, not total,
  failure); `latency_ms` on completed requests ~300 ms higher than
  baseline.
- Metrics: p95 latency alarm fires; error rate rises modestly
  (timeouts, not a clean outage).
- Confirm: `docker compose exec inventory tc qdisc show dev eth0`
  (expect the netem rule); time several orders and compare with
  baseline latency from a clean run.
- Observed: _fill in on first live run._
