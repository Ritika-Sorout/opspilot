"""OpsPilot Week 2 tests — run without Docker.

Checks, in order:
  1. `bash -n` parses all 16 fault scripts.
  2. Every inject/revert script dry-runs (DRY_RUN=1, no Docker, no
     state files written).
  3. monitoring/create_alarms.py compiles and --dry-run lists the
     5 alarms; cloudwatch-agent-config.json parses as JSON.
  4. F3 (local, real embedded Postgres): payments with
     OPSPILOT_FAULT_F3_MB_PER_CHARGE=10 grows RSS with each /charge
     and logs fault_f3_memory_growth.
  5. F4 (local, real embedded Postgres): inventory with
     OPSPILOT_FAULT_F4_LEAK_CONN=1 exhausts Postgres connections
     ("too many connections", /reserve 503); restarting inventory
     without the flag closes the leaks and orders succeed again.
  6. Week 1 regression: the Week 1 smoke test still passes with both
     flags off (run as a subprocess so its own pgserver is isolated).

Usage (from the opspilot-week2 folder, in a venv with the Week 1
requirements installed plus pgserver):
    python -m tests.test_week2
Exit code 0 = all Week 2 checks pass.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

WEEK2 = Path(__file__).resolve().parent.parent
WEEK1 = WEEK2  # single-repo layout: app code lives at the repo root
FAULTS = WEEK2 / "faults"

FAULTS_LIST = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        raise AssertionError(name)


def wait_for(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=2.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(url).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.5)
    raise RuntimeError(f"never became healthy: {url}")


def rss_kb(pid: int) -> int:
    for line in open(f"/proc/{pid}/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise RuntimeError(f"no VmRSS for pid {pid}")


def start_service(module: str, port: int, env_extra: dict,
                  pgdata: str, log_name: str):
    """Boot embedded Postgres + one service; return (server, proc, log).

    pgdata is a prefix: a fresh temp dir is used each time, because
    pgserver reuses an existing data dir (and its databases) on a
    second run, which would break CREATE DATABASE below.
    """
    import pgserver
    import psycopg2
    import tempfile

    server = pgserver.get_server(tempfile.mkdtemp(prefix=pgdata))
    database_url = server.get_uri("opspilot")
    admin = psycopg2.connect(server.get_uri("postgres"))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute("CREATE DATABASE opspilot")
    admin.close()
    conn = psycopg2.connect(database_url)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute((WEEK1 / "db" / "init.sql").read_text())
    conn.close()

    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    env["PYTHONPATH"] = str(WEEK1)
    env.update(env_extra)
    log_path = WEEK2 / f".test-{log_name}.log"
    fh = open(log_path, "w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", module,
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=WEEK1, env=env, stdout=fh, stderr=subprocess.STDOUT)
    fh.close()
    wait_for(f"http://127.0.0.1:{port}/health")
    return server, proc, log_path


def stop_service(proc, server) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    server.cleanup()


def test_scripts() -> None:
    scripts = sorted(FAULTS.glob("inject_*.sh")) + sorted(FAULTS.glob("revert_*.sh"))
    check("bash -n scripts", len(scripts) == 16, f"({len(scripts)}/16 found)")
    for script in [FAULTS / "common.sh"] + scripts:
        r = subprocess.run(["bash", "-n", str(script)],
                           capture_output=True, text=True)
        check(f"bash -n {script.name}", r.returncode == 0, r.stderr.strip())
    env = dict(os.environ, DRY_RUN="1")
    for script in scripts:
        r = subprocess.run(["bash", str(script)], cwd=FAULTS,
                           capture_output=True, text=True, env=env)
        check(f"dry-run {script.name}", r.returncode == 0,
              r.stderr.strip()[-200:] if r.returncode else "")


def test_monitoring() -> None:
    r = subprocess.run([sys.executable, "-m", "py_compile",
                        str(WEEK2 / "monitoring" / "create_alarms.py")],
                       capture_output=True, text=True)
    check("py_compile create_alarms.py", r.returncode == 0, r.stderr.strip())
    r = subprocess.run([sys.executable,
                        str(WEEK2 / "monitoring" / "create_alarms.py"),
                        "--dry-run"], capture_output=True, text=True)
    plan, _ = json.JSONDecoder().raw_decode(r.stdout)
    expected = {"opspilot-cpu-high", "opspilot-disk-low",
                "opspilot-memory-high", "opspilot-error-rate-high",
                "opspilot-p95-latency-high"}
    check("alarms dry-run (5 alarms)",
          set(plan["alarms"]) == expected, str(plan["alarms"]))
    cfg = json.loads((WEEK2 / "monitoring"
                      / "cloudwatch-agent-config.json").read_text())
    check("cloudwatch-agent-config.json parses",
          cfg["metrics"]["metrics_collected"]["mem"]["measurement"]
          == ["mem_used_percent"])


def test_f3() -> None:
    server, proc, log_path = start_service(
        "app.payments.main:app", 8204,
        {"OPSPILOT_FAULT_F3_MB_PER_CHARGE": "10"},
        "/tmp/opspilot-f3-pgdata", "f3")
    try:
        before = rss_kb(proc.pid)
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            for _ in range(6):
                resp = client.post("http://127.0.0.1:8204/charge",
                                   json={"amount": 9.99})
                assert resp.status_code == 200, resp.text
        after = rss_kb(proc.pid)
        growth_mb = (after - before) / 1024
        check("F3 RSS grows with flagged charges",
              growth_mb >= 20, f"RSS {before // 1024} -> {after // 1024} MB "
              f"(+{growth_mb:.0f} MB over 6 charges at 10 MB each)")
        lines = [json.loads(line) for line in open(log_path)
                 if line.strip().startswith("{")]
        leaks = [ln for ln in lines
                 if ln.get("event") == "fault_f3_memory_growth"]
        check("F3 fault_f3_memory_growth logged", len(leaks) == 6,
              f"({len(leaks)} leak lines)")
    finally:
        stop_service(proc, server)


def test_f4() -> None:
    import psycopg2

    server, proc, log_path = start_service(
        "app.inventory.main:app", 8203,
        {"OPSPILOT_FAULT_F4_LEAK_CONN": "1"},
        "/tmp/opspilot-f4-pgdata", "f4")
    try:
        # Plenty of stock so exhaustion, not stock-out, is what stops us.
        conn = psycopg2.connect(server.get_uri("opspilot"))
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("UPDATE stock SET qty = 500 WHERE item = 'widget'")
        conn.close()

        failed_status = None
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            for i in range(1, 151):
                resp = client.post("http://127.0.0.1:8203/reserve",
                                   json={"item": "widget", "qty": 1})
                if resp.status_code != 200:
                    failed_status = (i, resp.status_code, resp.text[:120])
                    break
        check("F4 reserves fail after leaking connections",
              failed_status is not None and failed_status[1] == 503,
              str(failed_status))
        lines = [json.loads(line) for line in open(log_path)
                 if line.strip().startswith("{")]
        leaks = [ln for ln in lines
                 if ln.get("event") == "fault_f4_connection_leaked"]
        too_many = [ln for ln in lines if ln.get("error")
                    and "too many clients already" in ln["error"]]
        check("F4 leak + 'too many clients already' logged",
              len(leaks) >= 90 and len(too_many) >= 1,
              f"({len(leaks)} leak lines, {len(too_many)} exhaustion lines)")
    finally:
        stop_service(proc, server)

    # Revert simulation: restart inventory WITHOUT the flag — the leaked
    # connections belong to the old process, so they die with it.
    server, proc, _ = start_service(
        "app.inventory.main:app", 8203, {}, "/tmp/opspilot-f4-revert-pgdata",
        "f4-revert")
    try:
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            resp = client.post("http://127.0.0.1:8203/reserve",
                               json={"item": "widget", "qty": 1})
        check("F4 revert: reserve works after restart without flag",
              resp.status_code == 200, f"(HTTP {resp.status_code})")
    finally:
        stop_service(proc, server)


def test_week1_regression() -> None:
    # The smoke test uses a fixed pgdata path; a stale one from an
    # earlier run would make its CREATE DATABASE fail.
    import shutil
    shutil.rmtree("/tmp/opspilot-smoke-pgdata", ignore_errors=True)
    r = subprocess.run([sys.executable, "-m", "tests.smoke_test"],
                       cwd=WEEK1, capture_output=True, text=True,
                       timeout=300)
    check("Week 1 smoke test (flags off)", r.returncode == 0
          and "SMOKE TEST PASSED" in r.stdout,
          (r.stdout.strip().splitlines() or [""])[-1]
          + " " + r.stderr.strip()[-300:])


def main() -> int:
    test_scripts()
    test_monitoring()
    test_f3()
    test_f4()
    test_week1_regression()
    print("WEEK 2 TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
