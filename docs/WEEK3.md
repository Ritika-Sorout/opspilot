# OpsPilot — Week 3: Triage engine, incident store, 3 auto-remediations, runbooks RB-05–RB-08

Spec: `opspilot-cascaderca-build-spec.docx`, sections 4–5 and the Master
checklist "Week 3 — Triage and remediation".
Status: **built 2026-12-06; verified here** (see "Pass check").
Weeks 1–2 are unchanged — Week 3 only reads their logs and calls
their revert-equivalent steps; it edits no Week 1 service code.

## What Week 3 is

| Piece | File | What it does |
|---|---|---|
| Rules | `triage/rules.yaml` | 8 rules, one per fault F1–F8, each mapping a log signature to a service and a runbook (RB-01–RB-08). Source: Week 2 `faults/signatures.md`. |
| Parser | `triage/parser.py` | Reads JSON log lines (Week 1 format) plus plain-text Compose output (F6 leaves no app logs). Window anchored at the latest log timestamp, not wall-clock time. Groups errors by service and by minute; computes per-service latency stats. |
| Triage CLI | `triage/analyze.py` | `triage analyze --since 10m` prints a ranked cause list (top 3) and a ticket-style summary. `--record` writes the top candidate to the incident store. |
| Incident store | `triage/incidents.sql`, `triage/store.py` | Postgres table `incidents` (spec fields: incident_id, started_at, detected_at, suspected_service, suspected_fault, confidence, runbook_id, summary, resolved_at). SQLite file is used only when `DATABASE_URL` is not set, so triage can be tested on this machine; on EC2 always use Postgres. |
| Auto-remediation | `remediation/remediate.py` | Only F1, F4, F6, F7. Dry-run by default; `--execute` needs `--confirm`; every action is logged as a `remediation_action` JSON line. |
| Runbooks | `runbooks/RB-05.md` … `RB-08.md` | F5 DNS, F6 port conflict, F7 bad config, F8 latency/loss — same format as RB-01–RB-04. |

## Triage accuracy (spec §4 "Done when")

`tests/accuracy.md` — synthetic fixtures, one per fault, in the real
Week 1 JSON log format, plus a live F4 check on real inventory logs:

```
Top-1: 8/8. Top-3: 8/8.
Live F4 check: real inventory-service logs, leak flag on, reserves
failed 503 — triage ranked inventory/F4 top-1.
```

## Run it (on the EC2 host, after deploying Weeks 1–2)

```bash
# Collect logs, then triage the last 10 minutes:
docker compose -f ../opspilot-week1/docker-compose.yml logs --since 10m > app.log
python -m triage.analyze analyze --since 10m --logs app.log
# Record the top candidate as an incident (Postgres on EC2):
DATABASE_URL=<redacted> \
  python -m triage.analyze analyze --since 10m --logs app.log --record

# Auto-remediation — dry-run first, always:
python -m remediation.remediate --fault F4            # dry-run, changes nothing
python -m remediation.remediate --fault F4 --execute --confirm
```

## Auto-remediation — what is automated, and what is refused

- F1: delete only the file the F1 injector creates (`fault-f1-fill`),
  never user data. Local mode needs `--target` pointing at the DB
  data dir; docker mode deletes it inside the db container.
- F4: delete the F4 override file, restart inventory (closes the
  leaked connections).
- F6: kill the port-8000 blocker (pid from `faults/runs/F6-blocker.pid`),
  start the gateway from the known-good base Compose file.
- F7: delete the F7 override file (the bad `DATABASE_URL`), restart
  orders from the known-good base Compose file.
- REFUSED, by design: F2, F3, F5, F8. F3 is manual in particular —
  a restart only delays the next OOM kill; the leak itself has to be
  fixed. (Correction to a loose line in Week 2's RB-03: Week 3
  auto-remediation does NOT restart the leaking payments service;
  the restart it automates is inventory, for F4.)

## Pass check (verified 2026-12-06 on this machine, no Docker here)

```bash
PYTHONPATH=/tmp/testpkgs python -m tests.test_week3
# 54 checks, exit 0 — WEEK 3 TESTS PASSED
```

- Rules: 8/8, one per fault, every runbook file present.
- Accuracy on fixtures: top-1 8/8, top-3 8/8 (confidences in
  `tests/accuracy.md`).
- CLI: `triage analyze` on the F4 fixture ranks inventory/F4 top-1
  (14 hits, 100% confidence) and prints the ticket summary.
- Incident store: SQLite round-trip (insert / list-open / resolve)
  plus the Postgres DDL and round-trip on a real embedded Postgres.
- Remediation guardrails: F4 dry-run prints the restart steps and
  changes nothing; `--execute` without `--confirm` refused; F2/F3/
  F5/F8 refused; F1 local mode deletes only `fault-f1-fill` and
  leaves a neighbouring user file untouched.
- Live F4: real inventory service with the leak flag, reserves
  failed 503, triage on its real log file ranked inventory/F4 top-1.

## What Week 3 does NOT do yet (needs the EC2 host)

- No live deployment: Weeks 1–2 are still not deployed to EC2, so
  no triage run has seen live logs yet. The F1/F2/F5/F6/F7/F8
  signatures are the spec's predicted ones from Week 2's
  `signatures.md` — correct `triage/rules.yaml` if the first live
  run shows a different signature, and record the observed line in
  `signatures.md` (the "Observed" fields are still blank for those).
- No CloudWatch alarm feed into triage: the engine reads log files
  only. Feeding alarm times in (for the Week 5 "time to detect"
  measurement) is Week 5 work.
- No LLM summary: the ticket summary is template-based, per the
  spec's priority rule (the LLM summary is droppable; runbooks and
  benchmarks are not).
- No CascadeRCA, no benchmarks, no postmortems — Weeks 4–5.

## To re-run the check yourself

Needs Python 3.11+; installs `pgserver` for the test-only Postgres
(the live-F4 and Postgres-store checks skip cleanly without it):

```bash
python3 -m venv .venv && .venv/bin/pip install -r ../opspilot-week1/requirements.txt pgserver pyyaml
.venv/bin/python -m tests.test_week3
```
