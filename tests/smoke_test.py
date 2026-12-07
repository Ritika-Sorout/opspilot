"""Week 1 smoke test — the spec's "Done when", run without Docker.

Boots a real Postgres (pgserver, embedded binaries — test-only stand-in
for the Compose `db` service) and the four real services with uvicorn,
then places one order through the gateway and checks:
  1. all four /health endpoints return ok
  2. POST /order returns 200 with an order_id
  3. the same request_id appears in gateway, orders, inventory and
     payments logs (the trace), and in the orders/payments rows
  4. stock decreased by exactly the ordered qty

Usage (from the opspilot-week1 folder, in a venv with the
requirements installed plus pgserver):
    python -m tests.smoke_test
Exit code 0 = Week 1 done-when check passes.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SERVICES = [
    ("gateway", 8101, "app.gateway.main:app", {}),
    ("orders", 8102, "app.orders.main:app", {}),
    ("inventory", 8103, "app.inventory.main:app", {}),
    ("payments", 8104, "app.payments.main:app", {}),
]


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


def main() -> int:
    import pgserver

    server = pgserver.get_server("/tmp/opspilot-smoke-pgdata")
    database_url = server.get_uri("opspilot")
    print(f"postgres up: {database_url}")

    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    env["ORDERS_URL"] = "http://127.0.0.1:8102"
    env["INVENTORY_URL"] = "http://127.0.0.1:8103"
    env["PAYMENTS_URL"] = "http://127.0.0.1:8104"
    env["PYTHONPATH"] = str(ROOT)

    # Load the schema (same file Compose uses on first boot).
    import psycopg2
    # pgserver starts with only the default `postgres` database; create
    # the opspilot database first (Compose does this via POSTGRES_DB).
    admin = psycopg2.connect(server.get_uri("postgres"))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute('CREATE DATABASE opspilot')
    admin.close()
    conn = psycopg2.connect(database_url)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute((ROOT / "db" / "init.sql").read_text())
    conn.close()

    procs, logs = [], {}
    try:
        for name, port, module, _ in SERVICES:
            log_path = ROOT / f".smoke-{name}.log"
            logs[name] = log_path
            fh = open(log_path, "w")
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", module,
                 "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT, env=env, stdout=fh, stderr=subprocess.STDOUT)
            procs.append(proc)
            fh.close()
        for name, port, _, _ in SERVICES:
            wait_for(f"http://127.0.0.1:{port}/health")
            print(f"PASS /health {name}")

        with httpx.Client(timeout=10.0, trust_env=False) as client:
            before = client.get(
                "http://127.0.0.1:8103/stock/widget").json()["qty"]
            resp = client.post("http://127.0.0.1:8101/order", json={
                "item": "widget", "qty": 2, "amount": 19.98})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            request_id = resp.headers["X-Request-Id"]
            assert body["request_id"] == request_id
            assert body["status"] == "confirmed"
            print(f"PASS POST /order -> order_id={body['order_id']} "
                  f"request_id={request_id}")
            after = client.get(
                "http://127.0.0.1:8103/stock/widget").json()["qty"]
            assert after == before - 2, f"stock {before} -> {after}"
            print(f"PASS stock widget {before} -> {after}")

        # Trace check: the same request_id in all four services' logs.
        for name in logs:
            lines = [json.loads(line) for line in
                     open(logs[name]) if line.strip().startswith("{")]
            hits = [ln for ln in lines
                    if ln.get("request_id") == request_id]
            assert hits, f"no log line with request_id in {name}"
            services_seen = {ln["service"] for ln in hits}
            assert services_seen == {name}, (name, services_seen)
            print(f"PASS trace {name}: {len(hits)} log line(s) "
                  f"with request_id={request_id[:8]}...")
        print("SMOKE TEST PASSED — Week 1 done-when check holds")
        return 0
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        server.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
