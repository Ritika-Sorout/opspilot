# OpsPilot — Week 1: the 4-service app, running

Spec: `opspilot-cascaderca-build-spec.docx`, sections 0–1.
Status: **built and smoke-tested 2026-12-05** (see "Pass check" below).
Next: Week 2 — 8 fault injectors + CloudWatch (not in this folder yet).

## What Week 1 is

Four services plus Postgres, on one plain Linux host with Docker Compose
(no Kubernetes — the spec's choice, and closer to the Support JD):

```
client -> gateway:8000 -> orders -> inventory (reserve stock)
                                -> payments  (charge, ledger)
                       orders + inventory + payments -> db (Postgres 16)
```

| Service | Job | Endpoints |
|---|---|---|
| gateway | front door only; mints/forwards `request_id` | `GET /health`, `POST /order` |
| orders | orchestrator: reserve, then charge, then write the order | `GET /health`, `POST /order` |
| inventory | stock; atomic reserve, 409 when short | `GET /health`, `POST /reserve`, `GET /stock/{item}` |
| payments | charge ledger (no real money) | `GET /health`, `POST /charge` |

Every log line is one JSON object on stdout:
`ts, service, level, request_id, event, error, latency_ms`.
One `request_id` (header `X-Request-Id`, generated when absent) is
carried gateway → orders → inventory/payments, so one order can be
traced across all four services' logs. That trace is the whole point
of Week 1 — it is what the Week 3 triage engine reads.

## Files, layer by layer

- `app/common/logging.py` — the JSON logger. One format, used by all
  four services; nothing logs any other way.
- `app/common/http.py` — `request_id` mint/propagate + a middleware
  that logs one `*_request_completed` line with `latency_ms` per
  request. `trust_env=False` on the internal client so a proxy env
  var can never hijack service-to-service calls (caught by the
  smoke test — see "Bugs found while testing").
- `app/common/db.py` — one short-lived Postgres connection per call.
  No pool in Week 1 on purpose: connection handling becomes fault
  F4 (exhaustion) in Week 2, so it stays visible.
- `app/{gateway,orders,inventory,payments}/main.py` — one service each.
  Read in that order: gateway (20 lines of logic) → orders (the
  orchestration) → inventory (the atomic `UPDATE … WHERE qty >=`)
  → payments (the ledger insert).
- `db/init.sql` — schema + seed stock (widget 100, gadget 50).
  Idempotent; Compose runs it on first boot.
- `docker-compose.yml` — 5 services, resource limits (0.5 CPU /
  512 MB per app service, 1 CPU / 1 GB for Postgres), `pg_isready`
  healthcheck gating the app services.
- `traffic/generate.py` — ~5 orders/sec against the gateway, one
  line per request with its `request_id`.
- `tests/smoke_test.py` — the spec's "Done when", runnable without
  Docker (embedded Postgres via `pgserver`, test-only).

## Run it (EC2)

```bash
# on the EC2 instance (Amazon Linux / Ubuntu, Docker + Compose installed)
git clone <your-private-repo> opspilot && cd opspilot
docker compose up --build -d
curl localhost:8000/health
curl -X POST localhost:8000/order -H 'Content-Type: application/json' \
  -d '{"item":"widget","qty":1,"amount":9.99}'
docker compose logs --tail 50
```

## Pass check (spec section 1 "Done when")

```bash
docker compose ps            # all 5 services up, db healthy
curl localhost:8000/order ... # 200, {"order_id": N, "status": "confirmed", ...}
docker compose logs | grep <request_id>   # the id appears in gateway,
                                          # orders, inventory AND payments
```

Verified 2026-12-05 on this machine (no Docker here, so the check ran
the real services + a real Postgres via `tests/smoke_test.py`):

```
PASS /health gateway / orders / inventory / payments
PASS POST /order -> order_id=1, status confirmed
PASS stock widget 100 -> 98        (qty 2 order)
PASS trace gateway/orders/inventory/payments: same request_id in all four
SMOKE TEST PASSED
traffic generator: 21/21 orders confirmed in 6 s
```

To re-run the check yourself (needs Python 3.11+; installs `pgserver`
for the test-only Postgres):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pgserver
.venv/bin/python -m tests.smoke_test
```

## Bugs found while testing (fixed in the code)

1. The smoke test assumed the `opspilot` database exists in the
   embedded Postgres — it does not; the test now creates it first
   (Compose does this via `POSTGRES_DB`, so production is unaffected).
2. `httpx` reads proxy env vars by default and tried to proxy the
   internal `http://orders:8000` calls through the VM's proxy, which
   broke service-to-service calls. Fixed with `trust_env=False` in
   `app/common/http.py` (and in the traffic generator + smoke test).
   On EC2 this matters exactly the same way if a proxy is set.

## What Week 1 does NOT do (Week 2+)

- No faults, no CloudWatch, no alarms, no triage engine, no
  runbooks, no auto-remediation, no CascadeRCA — those are Weeks 2–5.
- No auth, no TLS, no real payments. The gateway port (8000) is the
  only published port; restrict it with a security group on EC2.
- `docker compose` on EC2 is the deployment; there is no CI yet.

## Week 2 fault flags (added 2026-12-05, off by default)

Two debug flags, defined by the spec (section 2) and set only by the
Week 2 inject scripts through temporary Compose override files:

- payments: `OPSPILOT_FAULT_F3_MB_PER_CHARGE` — MB leaked per
  `/charge` (F3, memory leak / OOM).
- inventory: `OPSPILOT_FAULT_F4_LEAK_CONN=1` — leak one Postgres
  connection per `/reserve` (F4, connection exhaustion).

With both unset, behaviour is identical to the original Week 1 build
(the smoke test was re-run after adding them and still passes).
See `../opspilot-week2/README.md`.

## Cost note (spec section 0)

One small EC2 instance; set a billing alarm and **stop the instance
when you are not testing**. Week 1 needs it running only while you
place orders and read the logs.
