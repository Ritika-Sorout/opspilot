# OpsPilot — Week 2: 8 faults, CloudWatch, first 4 runbooks

Spec: `opspilot-cascaderca-build-spec.docx`, sections 2–3 and the Master
checklist "Week 2 — Faults and monitoring".
Status: **built 2026-12-05; partially verified here** (see "Pass check").
Week 1 (`../opspilot-week1/`) is unchanged in behaviour — the only
code edits are the two spec-defined debug flags, both OFF by default.

## What Week 2 is

| Fault | How it is injected | Expected symptom |
|---|---|---|
| F1 Disk full | `fallocate` a fill file on the DB volume | Write errors in inventory and orders |
| F2 CPU hog | Python busy-loop inside the inventory container | Latency spike across the chain |
| F3 Memory leak / OOM | `OPSPILOT_FAULT_F3_MB_PER_CHARGE=10` on payments | Container memory climbs, then OOM kill |
| F4 DB connection exhaustion | `OPSPILOT_FAULT_F4_LEAK_CONN=1` on inventory | `too many clients already` errors |
| F5 DNS failure | `payments` pointed at a blackhole IP in orders' `/etc/hosts` | Orders cannot reach payments |
| F6 Port conflict | A blocker holds host port 8000, gateway fails to bind | Gateway fails to start |
| F7 Bad config deploy | `DATABASE_URL` pointed at `db-wrong` via Compose override | Connection refused on startup |
| F8 Network latency / loss | `tc netem delay 300ms loss 10%` on inventory's interface | Timeouts and retries |

Every fault has an inject script, a revert script, and a signature in
`faults/signatures.md`. Every inject writes its injection timestamp to
`faults/runs/<F>.log` — that timestamp plus the CloudWatch alarm time
is the Week 5 "time to detect". Runbooks RB-01–RB-04 (F1–F4) are in
`runbooks/`; RB-05–RB-08 are Week 3.

## Run it (on the EC2 instance, from the Week 1 folder's host)

```bash
cd opspilot-week2/faults
./inject_F1.sh        # inject one fault
./revert_F1.sh        # revert it — always revert before the next fault
```

One fault at a time. Never run a fault on a host that holds real data:
F1 deliberately fills the DB volume, F3 deliberately OOM-kills a
container. This is a test instance only.

## The two Week 1 code edits (fault flags, spec §2)

- `opspilot-week1/app/payments/main.py` — `OPSPILOT_FAULT_F3_MB_PER_CHARGE`
  (MB leaked per `/charge`; default 0 = off). Logs WARNING
  `fault_f3_memory_growth` with the running total and RSS.
- `opspilot-week1/app/inventory/main.py` — `OPSPILOT_FAULT_F4_LEAK_CONN=1`
  (leak one Postgres connection per `/reserve`; default off). Logs
  WARNING `fault_f4_connection_leaked`. `/reserve` now also returns
  503 with an ERROR `reserve_failed` log line when the DB refuses a
  connection, instead of an unlogged 500 — that is what the Week 3
  triage engine greps for.

Both flags are set only by the F3/F4 inject scripts, through a
temporary Compose override file that the revert script removes. With
the flags unset, Week 1 behaviour is identical — the smoke test was
re-run after the edits and still passes (see "Pass check").

## Monitoring (`monitoring/`)

- `cloudwatch-agent-config.json` — CloudWatch agent config for the
  EC2 host: CPU, memory, disk (memory and disk are not default EC2
  metrics) and Docker logs shipped to CloudWatch Logs.
- `create_alarms.py` — creates the five spec alarms (CPU, disk,
  memory, error rate, p95 latency) plus the log metric filters they
  need, with `--dry-run` to preview. **Not run yet** — it needs AWS
  credentials and a region on the EC2 host; there is no AWS access
  on this machine.

## Pass check (verified 2026-12-05 on this machine, no Docker here)

```bash
bash -n faults/*.sh                     # all 16 scripts parse
DRY_RUN=1 faults/inject_F1.sh ...       # every inject/revert dry-runs
python3 -m py_compile monitoring/create_alarms.py
python3 -m tests.test_week2             # F3 + F4 against a real embedded
                                        # Postgres, plus Week 1 smoke regression
```

Results from the run (`python3 -m tests.test_week2`, exit 0, 43 checks):

```
PASS bash -n: 16/16 fault scripts (+ common.sh)
PASS dry-run: 16/16 inject/revert scripts
PASS F3: payments RSS 58 -> 118 MB (+60 MB over 6 charges at 10 MB each),
     fault_f3_memory_growth logged (6 lines)
PASS F4: reserve #100 -> 503 "database unavailable" after 99 leaked
     connections; "sorry, too many clients already" logged; restart
     inventory without the flag -> reserve 200 again (revert works)
PASS Week 1 smoke test (flags off): SMOKE TEST PASSED
WEEK 2 TESTS PASSED
```

## What Week 2 does NOT do yet (needs the EC2 host)

- No live CloudWatch agent or alarms — `monitoring/` is ready to
  run on EC2, but nothing has been deployed there yet. Week 1 itself
  has only been smoke-tested locally; it has not been deployed to
  EC2 either. Deploy Week 1 first (`../opspilot-week1/README.md`),
  then run the fault scripts there.
- F1, F2, F5, F6, F7, F8 inject/revert scripts are **not yet run
  against live Docker** — they were syntax-checked and dry-run here.
  Their first live run is on EC2; record the log/metric signature
  of each in `faults/signatures.md` when you see it, and correct the
  script if the signature differs.
- No triage engine, no auto-remediation, no CascadeRCA — Weeks 3–5.
- F8's `tc` may need installing inside the container on first run
  (`apt-get install -y iproute2` — the script does this if `tc` is
  missing) and the container needs the `NET_ADMIN` capability, which
  the F8 override file adds.
