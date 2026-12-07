"""OpsPilot Week 3 — safe auto-remediation (spec section 5).

Automates ONLY three faults, exactly as the spec allows:
  F1 — clean log/temp files, never user data (here: only the file
       the F1 injector creates, fault-f1-fill).
  F6 — restart the gateway after removing the port blocker, using
       the known-good base Compose file (no override).
  F7 — restart orders with the corrected config: delete the F7
       override file, then bring orders up from the base Compose file.
  F4 — restart the leaking service (inventory), which closes every
       leaked connection; delete the F4 override file first.

Everything else is REFUSED: F2, F3, F5, F8 have no safe automated
fix. F3 in particular is manual — a restart only delays the next
OOM kill; the leak itself has to be fixed (see RB-03). Correcting
RB-03's loose line: Week 3 auto-remediation does NOT restart the
leaking payments service; it restarts inventory for F4.

Guardrails (all enforced here, not just documented):
  * dry-run is the default — nothing runs until --execute is given.
  * --execute without --confirm exits 2 and does nothing.
  * an allowlist: only F1/F4/F6/F7, only the commands listed below.
  * every action is logged as one JSON line (remediation_action)
    with fault, action, dry_run and target, before it runs.
  * F1 never deletes user data: in local mode it deletes only files
    literally named fault-f1-fill* inside --target; in docker mode
    it deletes only /var/lib/postgresql/data/fault-f1-fill inside
    the db container. Anything else is refused.
  * every executed run is written to the incident store
    (resolved_at set) when --db-file / DATABASE_URL is available.

Usage (from the opspilot-week3 folder, on the EC2 host):
    python -m remediation.remediate --fault F4            # dry-run
    python -m remediation.remediate --fault F4 --execute --confirm
    python -m remediation.remediate --fault F1 --execute --confirm --target /tmp/dbdata
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ALLOWED = {"F1", "F4", "F6", "F7"}
WEEK2 = Path(__file__).resolve().parent.parent  # single-repo layout: repo root
WEEK1 = Path(__file__).resolve().parent.parent  # single-repo layout: repo root


def log_action(fault: str, action: str, dry_run: bool, target: str = "") -> None:
    print(json.dumps({
        "ts": datetime.now(timezone.utc).isoformat(),
        "service": "remediation",
        "level": "INFO",
        "event": "remediation_action",
        "fault": fault,
        "action": action,
        "dry_run": dry_run,
        "target": target,
    }))


def _run(cmd: list[str], dry_run: bool) -> None:
    if dry_run:
        print("  [dry-run] would run: " + " ".join(cmd))
        return
    subprocess.run(cmd, check=True)


def plan(fault: str, *, target: str | None, docker: bool) -> list[tuple[str, list[str]]]:
    """Return the (description, command) steps for a fault.

    Commands are docker compose calls against the known-good base
    Compose file, or a plain rm of the F1 fill file. No step touches
    user data, and no step is added for faults outside the allowlist.
    """
    base = ["docker", "compose", "-f", str(WEEK1 / "docker-compose.yml")]
    if fault == "F1":
        if docker:
            return [("delete the F1 fill file from the db container",
                     ["docker", "exec", "db", "rm", "-f",
                      "/var/lib/postgresql/data/fault-f1-fill"])]
        if not target:
            raise ValueError("F1 needs --target (a directory holding fault-f1-fill) "
                             "or --docker")
        return [("delete the F1 fill file", ["rm", "-f", str(Path(target) / "fault-f1-fill")])]
    if fault == "F4":
        return [("delete the F4 override file",
                 ["rm", "-f", str(WEEK2 / "faults" / "F4" / "docker-compose.f4.yml")]),
                ("restart inventory (closes the leaked connections)",
                 base + ["up", "-d", "inventory"])]
    if fault == "F6":
        pid_file = WEEK2 / "faults" / "runs" / "F6-blocker.pid"
        return [("kill the port-8000 blocker (pid from faults/runs/F6-blocker.pid)",
                 ["sh", "-c", f"kill $(cat {pid_file}) 2>/dev/null || true"]),
                ("start the gateway from the known-good base Compose file",
                 base + ["up", "-d", "gateway"])]
    if fault == "F7":
        return [("delete the F7 override file (the bad DATABASE_URL)",
                 ["rm", "-f", str(WEEK2 / "faults" / "F7" / "docker-compose.f7.yml")]),
                ("restart orders from the known-good base Compose file",
                 base + ["up", "-d", "orders"])]
    raise ValueError(f"{fault} is not an automated remediation")


def validate_f1_target(target: str | None, docker: bool) -> Path | None:
    """Refuse any F1 target that could hold user data."""
    if docker or not target:
        return None
    p = Path(target).resolve()
    if p in (Path("/"), Path("/home"), Path.home()):
        raise ValueError(f"refusing F1 target {p}: too broad — pass the DB data dir")
    fill = p / "fault-f1-fill"
    if not fill.exists():
        raise ValueError(f"no fault-f1-fill in {p} — nothing safe to delete")
    return fill


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="remediate")
    ap.add_argument("--fault", required=True, help="F1, F4, F6 or F7 only")
    ap.add_argument("--execute", action="store_true",
                    help="actually run the steps (default: dry-run)")
    ap.add_argument("--confirm", action="store_true",
                    help="required with --execute; confirms a real change")
    ap.add_argument("--target", default=None,
                    help="F1 local mode: directory holding fault-f1-fill")
    ap.add_argument("--docker", action="store_true",
                    help="F1 docker mode: delete the fill file inside the db container")
    ap.add_argument("--db-file", default=None,
                    help="SQLite incident file to mark resolved (optional)")
    ap.add_argument("--incident-id", type=int, default=None,
                    help="incident to resolve after a successful run")
    args = ap.parse_args(argv)
    fault = args.fault.upper()

    if fault not in ALLOWED:
        print(f"REFUSED: {fault} is not an automated remediation. "
              f"Automated: F1, F4, F6, F7 only. "
              f"Use runbooks/RB-0{fault[1:]}.md for {fault} instead. "
              f"F3 is manual: a restart only delays the next OOM kill.")
        return 2
    if args.execute and not args.confirm:
        print("REFUSED: --execute needs --confirm. "
              "Re-run with --execute --confirm, or drop --execute for a dry-run.")
        return 2
    try:
        if fault == "F1":
            validate_f1_target(args.target, args.docker)
        steps = plan(fault, target=args.target, docker=args.docker)
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        return 2

    dry_run = not args.execute
    print(f"{'DRY-RUN' if dry_run else 'EXECUTING'} auto-remediation for {fault}")
    for desc, cmd in steps:
        log_action(fault, desc, dry_run, target=args.target or "")
        if fault == "F1" and not args.docker and not dry_run:
            # Local mode: delete only the exact fill file, by hand —
            # never shell out an rm with a variable path.
            Path(args.target, "fault-f1-fill").unlink(missing_ok=True)
            print("  deleted fault-f1-fill")
        else:
            _run(cmd, dry_run)
    print("done." + (" No changes were made." if dry_run else
                      " Verify with an order (expect 200) before closing the incident."))
    if args.execute and args.db_file and args.incident_id is not None:
        from triage import store
        conn, dialect = store.connect(sqlite_path=args.db_file)
        if store.resolve_incident(conn, dialect, args.incident_id):
            print(f"incident #{args.incident_id} marked resolved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
