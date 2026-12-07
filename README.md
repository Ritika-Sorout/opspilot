# OpsPilot

A small production-style system built to practise **support engineering**: a 4-service app on a plain Linux host, deliberately broken in 8 controlled ways, with monitoring, log triage, runbooks, and guarded auto-remediation.

```
client -> gateway -> orders -> inventory (reserve stock)
                           -> payments  (charge, ledger)
                  orders + inventory + payments -> Postgres 16
```

Every log line is JSON (`ts, service, level, request_id, event, error, latency_ms`), and one `request_id` is carried across all four services — so any order can be traced end to end, and the triage engine can rank likely root causes from logs alone.

## What's inside

| Part | Folder | Status |
|---|---|---|
| 4 FastAPI services + Postgres, Docker Compose | `app/`, `db/`, `docker-compose.yml` | Built, smoke-tested |
| Traffic generator (~5 orders/sec) | `traffic/` | Built |
| 8 fault injectors + reverts (disk full, CPU hog, OOM leak, DB connection exhaustion, DNS failure, port conflict, bad config, network latency/loss) | `faults/` | Built |
| CloudWatch agent config + alarm creation (CPU, memory, disk, error rate, p95 latency) | `monitoring/` | Code ready — not yet run against AWS |
| Log triage engine: signature rules → ranked root-cause list + ticket summary, incident store | `triage/` | Built, tested |
| Guarded auto-remediation (F1, F4, F6, F7 only; dry-run by default, confirmation required, every action logged) | `remediation/` | Built, tested |
| Runbooks RB-01–RB-08, one per fault | `runbooks/` | Written |
| Cascade root-cause ranker (Hawkes-style outgoing excitation over error-event streams) + live hook into OpsPilot logs | `cascade/` | Built, tested |
| Incident report generator — one self-contained HTML page (ranked causes, cascade ranking, error timeline) | `triage/report.py` | Built, tested |
| Local triage benchmark (8 fixtures × 5 trials) with methodology note | `benchmarks/` | Run — see below |
| Postmortems PM-01–PM-03 (F4, F1, F5) | `postmortems/` | Written |
| GitHub Actions CI (all test suites on every push) | `.github/workflows/ci.yml` | Configured |
| Tests: smoke test, fault/f3–f4 suite, triage/remediation suite, cascade suite | `tests/` | Passing locally (see below) |

Per-week build notes: `docs/WEEK1.md`, `docs/WEEK2.md`, `docs/WEEK3.md`.

## Quick start (EC2 / any Linux host with Docker)

```bash
git clone <this-repo> opspilot && cd opspilot
docker compose up --build -d
curl localhost:8000/health
curl -X POST localhost:8000/order -H 'Content-Type: application/json' \
  -d '{"item":"widget","qty":1,"amount":9.99}'
docker compose logs | grep <request_id>   # same id in all 4 services
```

Set a billing alarm and stop the instance when not testing.

## Inject a fault, triage it, fix it

```bash
cd faults && ./inject_F4.sh && cd ..     # leak DB connections in inventory
docker compose logs --since 10m > app.log
python -m triage.analyze analyze --since 10m --logs app.log
# -> ranked causes + runbook link (RB-04) + ticket-style summary
python -m remediation.remediate --fault F4            # dry-run first
python -m remediation.remediate --fault F4 --execute --confirm
cd faults && ./revert_F4.sh
```

One fault at a time, always revert before the next. Never run faults on a host with real data — F1 fills a disk on purpose, F3 OOM-kills a container on purpose.

## Test results (local, no Docker — real services + embedded Postgres)

```
Week 1 smoke test:  PASS — /health x4, POST /order confirmed, stock 100->98,
                    same request_id traced across all 4 services
Week 2 suite:       PASS — 43 checks (fault scripts parse + dry-run, F3/F4 live)
Week 3 suite:       PASS — 54 checks; triage top-1 8/8 and top-3 8/8 on
                    per-fault log fixtures, plus a live F4 check on real logs
Cascade suite:      PASS — known-origin synthetic cascades ranked correctly
Local benchmark:    top-1 8/8, top-3 8/8 (benchmarks/results.csv)
```

Re-run:
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pgserver
.venv/bin/python -m tests.smoke_test
.venv/bin/python -m tests.test_week2
.venv/bin/python -m tests.test_week3
```

## Benchmarks

**Local (done):** `benchmarks/results.csv` — triage accuracy and runtime
on the 8 per-fault log fixtures, 5 trials each (top-1 8/8, top-3 8/8).
Scope and limits are stated in `benchmarks/methodology.md`.

**EC2 / Week 5 (not done yet):** to be measured on the live system,
5 trials per fault, medians reported with raw runs: time to detect
(injection → alarm), time to root cause (manual vs triage), recovery
time (manual vs automated). Those numbers stay absent until the runs
exist — no placeholder numbers.

## Limitations

- `docker compose up` and the CloudWatch alarms have **not yet been run on EC2** — everything above was verified locally without Docker (real Postgres via `pgserver`, real services). The EC2 run is the next step.
- Triage accuracy above is on synthetic per-fault log fixtures plus one live F4 check, not yet on the full live system.
- No auth, no TLS, no real payments. Only the gateway port is published; restrict it with a security group.
- `cascade/` is a lightweight Hawkes-style ranker and a live hook into OpsPilot's own logs. The full offline CascadeRCA evaluation on the RCAEval RE1-OB benchmark (125 cases, against a reproduced baseline) is **not** done and is not claimed anywhere in this repo.

## Layout

```
app/  gateway, orders, inventory, payments (+ common logging/http/db)
db/   init.sql (schema + seed stock)
traffic/  load generator
faults/  inject_*.sh / revert_*.sh, signatures.md
monitoring/  CloudWatch agent config, create_alarms.py
triage/  parser, rules.yaml, analyze CLI, incident store, HTML report
remediation/  guarded auto-fix
cascade/  Hawkes-style cascade root-cause ranker
runbooks/  RB-01..RB-08
postmortems/  PM-01..PM-03
benchmarks/  local benchmark + methodology (EC2 benchmarks pending)
tests/  smoke + week suites + cascade suite
docs/  per-week build notes
```
