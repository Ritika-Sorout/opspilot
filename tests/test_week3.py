"""OpsPilot Week 3 tests — run without Docker.

Checks, in order:
  1. rules.yaml loads: 8 rules, one per fault, each with a service,
     a runbook, and RB-01..RB-08 all present as files.
  2. Triage accuracy on synthetic log fixtures, one per fault:
     top-1 must name the right service and fault for all 8 faults,
     and top-3 must contain it (spec section 4 "Done when").
     Results are written to tests/accuracy.md.
  3. `triage analyze` CLI end-to-end on the F4 fixture (prints the
     ranked list and the ticket summary).
  4. Incident store round-trip: SQLite insert / list-open / resolve,
     plus the Postgres DDL + round-trip when pgserver is available
     (skipped, not failed, when it is not installed).
  5. Remediation guardrails: dry-run is the default; --execute
     without --confirm is refused; F2/F3/F5/F8 are refused outright;
     F1 in local mode deletes only fault-f1-fill and refuses a
     target with no fill file; F4 dry-run prints the restart steps
     and runs nothing.
  6. Live F4 check (pgserver only, skipped otherwise): run the real
     inventory service with the leak flag, exhaust its connections,
     and run triage on its real log file — top-1 must be F4.

Usage (from the opspilot-week3 folder; needs the Week 1
requirements plus pgserver for checks 4b/6, PyYAML for all):
    PYTHONPATH=/tmp/testpkgs python -m tests.test_week3
Exit code 0 = all Week 3 checks pass.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEEK3 = Path(__file__).resolve().parent.parent
WEEK1 = WEEK3  # single-repo layout: app code lives at the repo root
sys.path.insert(0, str(WEEK3))

from triage import parser as logparser  # noqa: E402
from triage.analyze import load_rules, rank  # noqa: E402
from triage import store  # noqa: E402

BASE = datetime(2026, 12, 6, 10, 0, 0, tzinfo=timezone.utc)
EXPECTED = {
    "F1": "inventory", "F2": "inventory", "F3": "payments",
    "F4": "inventory", "F5": "orders", "F6": "gateway",
    "F7": "orders", "F8": "inventory",
}


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        raise AssertionError(name)


def line(ts, service, level, event, error=None, latency=None):
    return json.dumps({
        "ts": (BASE + timedelta(seconds=ts)).isoformat(),
        "service": service, "level": level, "request_id": f"r{ts}",
        "event": event, "error": error, "latency_ms": latency,
    })


def normal(ts, service="gateway"):
    return line(ts, service, "INFO", f"{service}_request_completed",
                None, 42.0)


def fixtures() -> dict[str, list[str]]:
    """One synthetic log per fault, in the real Week 1 JSON format."""
    f: dict[str, list[str]] = {}
    f["F1"] = [normal(0, "gateway")] + [
        line(20 + i * 20, "inventory", "ERROR", "reserve_failed",
             "could not extend file: No space left on device")
        for i in range(10)] + [
        line(240 + i * 20, "orders", "ERROR", "reserve_failed",
             "inventory unavailable") for i in range(3)]
    f["F2"] = [line(i * 20, svc, "INFO", f"{svc}_request_completed",
                    None, lat)
               for i, (svc, lat) in enumerate(
                   [("inventory", 1800.0), ("orders", 1500.0),
                    ("gateway", 1400.0), ("inventory", 2200.0),
                    ("orders", 1600.0), ("inventory", 2500.0),
                    ("gateway", 1300.0), ("inventory", 1900.0)])]
    f["F3"] = [line(20 + i * 20, "payments", "WARNING",
                    "fault_f3_memory_growth",
                    "leaked_mb_total growing") for i in range(10)] + [
        "Out of memory: Killed process 1234 (payments)",
        line(300, "payments", "INFO", "startup", None, None)]
    f["F4"] = [line(20 + i * 10, "inventory", "WARNING",
                    "fault_f4_connection_leaked",
                    f"leaked_connections={i + 1}") for i in range(8)] + [
        line(120 + i * 20, "inventory", "ERROR", "reserve_failed",
             "FATAL: sorry, too many clients already") for i in range(6)]
    f["F5"] = [line(20 + i * 20, "orders", "ERROR", "charge_failed",
                    "Name or service not known (payments)") for i in range(8)] + [
        normal(300, "inventory"), normal(320, "gateway")]
    # F5 note: no payments lines at all — payments is silent.
    f["F6"] = [
        "docker compose up -d gateway",
        "Bind for 0.0.0.0:8000 failed: port is already allocated",
        line(60, "orders", "INFO", "startup", None, None)]
    f["F7"] = [line(20 + i * 20, "orders", "ERROR", "order_failed",
                    'could not translate host name "db-wrong" to address')
               for i in range(8)] + [normal(300, "inventory")]
    f["F8"] = [line(i * 20, "inventory", "INFO",
                    "inventory_request_completed", None, 340.0 + i * 10)
               for i in range(8)] + [
        line(200 + i * 20, "orders", "ERROR", "charge_failed",
             "timeout after 10000ms calling inventory") for i in range(4)]
    return f


def test_rules() -> list[dict]:
    rules = load_rules(WEEK3 / "triage" / "rules.yaml")
    check("rules.yaml: 8 rules", len(rules) == 8, f"({len(rules)})")
    check("rules cover F1..F8",
          {r["fault"] for r in rules} == set(EXPECTED))
    for r in rules:
        rb = WEEK3 / "runbooks" / f"{r['runbook']}.md"
        check(f"runbook {r['runbook']} exists for {r['fault']}", rb.exists())
        check(f"rule {r['fault']} service matches signature",
              r["service"] == EXPECTED[r["fault"]])
    return rules


def test_accuracy(rules) -> None:
    rows = []
    top1 = top3 = 0
    for fault, lines in fixtures().items():
        records = [logparser.parse_line(l) for l in lines]
        window = logparser.in_window(records, 60)
        summary = logparser.summarise(window)
        ranked = rank(window, rules, summary)
        got1 = (ranked[0]["fault"], ranked[0]["service"]) if ranked else (None, None)
        ok1 = got1 == (fault, EXPECTED[fault])
        ok3 = any((c["fault"], c["service"]) == (fault, EXPECTED[fault])
                  for c in ranked[:3])
        top1 += ok1
        top3 += ok3
        check(f"accuracy {fault}: top-1 {got1[0]}/{got1[1]}",
              ok1, f"ranked: {[(c['fault'], c['service']) for c in ranked[:3]]}")
        rows.append((fault, EXPECTED[fault], got1[0], got1[1],
                     ranked[0]["confidence"] if ranked else 0, ok1, ok3))
    check("accuracy: top-1 8/8", top1 == 8, f"({top1}/8)")
    check("accuracy: top-3 8/8", top3 == 8, f"({top3}/8)")
    out = ["# OpsPilot Week 3 — triage accuracy (spec §4 'Done when')\n",
           "Synthetic fixtures, one per fault, in the real Week 1 JSON",
           "log format; window 60 min anchored at the latest log line.",
           "Live F4 check below is on real inventory-service logs.\n",
           "| Fault | Expected | Top-1 | Confidence | Top-1 ok | Top-3 ok |",
           "|---|---|---|---|---|---|"]
    for fault, svc, g1, gs, conf, ok1, ok3 in rows:
        out.append(f"| {fault} | {svc} | {g1}/{gs} | {conf:.0%} | "
                   f"{'yes' if ok1 else 'no'} | {'yes' if ok3 else 'no'} |")
    out.append(f"\nTop-1: {top1}/8. Top-3: {top3}/8.")
    (WEEK3 / "tests" / "accuracy.md").write_text("\n".join(out) + "\n")


def test_cli() -> None:
    fixture = WEEK3 / "tests" / ".f4-fixture.log"
    fixture.write_text("\n".join(fixtures()["F4"]) + "\n")
    r = subprocess.run(
        [sys.executable, "-m", "triage.analyze", "analyze",
         "--since", "60m", "--logs", str(fixture)],
        cwd=WEEK3, capture_output=True, text=True)
    check("CLI analyze exits 0", r.returncode == 0, r.stderr.strip()[-200:])
    check("CLI ranks F4 top-1", "1. inventory / F4" in r.stdout, r.stdout[:400])
    check("CLI prints ticket summary", "INCIDENT" in r.stdout and "RB-04" in r.stdout)
    fixture.unlink()


def test_store_sqlite() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "incidents.db")
        conn, dialect = store.connect(sqlite_path=db)
        iid = store.insert_incident(
            conn, dialect, started_at=BASE, suspected_service="inventory",
            suspected_fault="F4", confidence=0.9, runbook_id="RB-04",
            summary="test incident")
        check("store: insert returns id 1", iid == 1, f"(id={iid})")
        open_rows = store.list_open(conn, dialect)
        check("store: 1 open incident", len(open_rows) == 1)
        check("store: resolve works",
              store.resolve_incident(conn, dialect, iid) is True)
        check("store: 0 open after resolve",
              len(store.list_open(conn, dialect)) == 0)


def test_store_postgres() -> None:
    try:
        import pgserver
        import psycopg2  # noqa: F401
    except ImportError:
        print("SKIP postgres store test (pgserver not installed)")
        return
    server = pgserver.get_server(tempfile.mkdtemp(prefix="opspilot-w3-pg"))
    try:
        url = server.get_uri("postgres")
        conn, dialect = store.connect(database_url=url)
        check("store postgres: dialect", dialect == "postgres")
        ddl = (WEEK3 / "triage" / "incidents.sql").read_text()
        conn.cursor().execute(ddl)
        conn.commit()
        iid = store.insert_incident(
            conn, dialect, started_at=BASE, suspected_service="orders",
            suspected_fault="F5", confidence=0.8, runbook_id="RB-05",
            summary="postgres test incident")
        check("store postgres: insert + list-open",
              len(store.list_open(conn, dialect)) == 1, f"(id={iid})")
        check("store postgres: resolve",
              store.resolve_incident(conn, dialect, iid) is True)
    finally:
        server.cleanup()


def run_py(args, cwd=WEEK3):
    return subprocess.run([sys.executable, "-m", "remediation.remediate"] + args,
                          cwd=cwd, capture_output=True, text=True)


def test_remediation() -> None:
    r = run_py(["--fault", "F4"])
    check("remediation F4 dry-run exits 0", r.returncode == 0, r.stderr[-200:])
    check("remediation F4 dry-run prints restart",
          "up -d inventory" in r.stdout and "DRY-RUN" in r.stdout)
    check("remediation F4 dry-run changes nothing",
          "No changes were made." in r.stdout)
    r = run_py(["--fault", "F4", "--execute"])
    check("remediation --execute without --confirm refused",
          r.returncode == 2 and "REFUSED" in r.stdout)
    for fault in ("F2", "F3", "F5", "F8"):
        r = run_py(["--fault", fault])
        check(f"remediation {fault} refused (not automated)",
              r.returncode == 2 and "REFUSED" in r.stdout)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        r = run_py(["--fault", "F1", "--target", str(target)])
        check("remediation F1 refuses target with no fill file",
              r.returncode == 2 and "REFUSED" in r.stdout)
        (target / "fault-f1-fill").write_text("x" * 100)
        (target / "keep-me.txt").write_text("user data — must survive")
        r = run_py(["--fault", "F1", "--target", str(target)])
        check("remediation F1 dry-run lists the fill file only",
              r.returncode == 0 and "fault-f1-fill" in r.stdout
              and "keep-me" not in r.stdout)
        check("remediation F1 dry-run deletes nothing",
              (target / "fault-f1-fill").exists())
        r = run_py(["--fault", "F1", "--target", str(target),
                    "--execute", "--confirm"])
        check("remediation F1 execute deletes the fill file",
              r.returncode == 0 and not (target / "fault-f1-fill").exists())
        check("remediation F1 execute keeps user data",
              (target / "keep-me.txt").exists())


def test_live_f4() -> None:
    """Real inventory logs -> triage must rank F4 top-1 (pgserver only)."""
    try:
        import pgserver
        import psycopg2
        import httpx
    except ImportError:
        print("SKIP live F4 triage test (pgserver not installed)")
        return
    server = pgserver.get_server(tempfile.mkdtemp(prefix="opspilot-w3-f4-pg"))
    url = server.get_uri("opspilot")
    admin = psycopg2.connect(server.get_uri("postgres"))
    admin.autocommit = True
    admin.cursor().execute("CREATE DATABASE opspilot")
    admin.close()
    conn = psycopg2.connect(url)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute((WEEK1 / "db" / "init.sql").read_text())
        cur.execute("UPDATE stock SET qty = 500 WHERE item = 'widget'")
    conn.close()
    env = dict(os.environ)
    env["DATABASE_URL"] = url
    # Keep any PYTHONPATH the test was run with (e.g. /tmp/testpkgs
    # for pgserver/uvicorn in this environment) — Week 2's version
    # replaced it outright, which only works inside a venv.
    existing = os.environ.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(WEEK1) + (os.pathsep + existing if existing else "")
    env["OPSPILOT_FAULT_F4_LEAK_CONN"] = "1"
    log_path = WEEK3 / "tests" / ".live-f4.log"
    fh = open(log_path, "w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.inventory.main:app",
         "--host", "127.0.0.1", "--port", "8203"],
        cwd=WEEK1, env=env, stdout=fh, stderr=subprocess.STDOUT)
    fh.close()
    try:
        healthy = False
        deadline = time.monotonic() + 30
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            while time.monotonic() < deadline:
                try:
                    if client.get("http://127.0.0.1:8203/health").status_code == 200:
                        healthy = True
                        break
                except httpx.HTTPError:
                    time.sleep(0.5)
            check("live F4: inventory service becomes healthy", healthy)
            failed = False
            for _ in range(1, 151):
                resp = client.post("http://127.0.0.1:8203/reserve",
                                   json={"item": "widget", "qty": 1})
                if resp.status_code != 200:
                    failed = resp.status_code == 503
                    break
        check("live F4: reserves fail with 503", failed)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        server.cleanup()
    records = logparser.read_logs([str(log_path)])
    window = logparser.in_window(records, 60)
    summary = logparser.summarise(window)
    ranked = rank(window, load_rules(WEEK3 / "triage" / "rules.yaml"), summary)
    check("live F4: triage top-1 is inventory/F4",
          bool(ranked) and (ranked[0]["fault"], ranked[0]["service"]) == ("F4", "inventory"),
          str([(c["fault"], c["service"]) for c in ranked[:3]]))
    (WEEK3 / "tests" / "accuracy.md").read_text()
    with open(WEEK3 / "tests" / "accuracy.md", "a") as fh:
        fh.write("\nLive F4 check: real inventory-service logs, leak flag on, "
                 "reserves failed 503 — triage ranked inventory/F4 top-1.\n")
    log_path.unlink(missing_ok=True)


def main() -> int:
    rules = test_rules()
    test_accuracy(rules)
    test_cli()
    test_store_sqlite()
    test_store_postgres()
    test_remediation()
    test_live_f4()
    print("WEEK 3 TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
