"""OpsPilot Week 3 — triage engine (spec section 4).

Usage (from the opspilot-week3 folder):
    python -m triage.analyze analyze --since 10m --logs app.log [app2.log ...]
    python -m triage.analyze analyze --since 10m --logs app.log --record --db-file incidents.db

Prints a ranked cause list plus a ticket-style summary. With
--record it also writes the top candidate to the incident store
(Postgres when DATABASE_URL is set, else the --db-file SQLite file).

Scoring, per rule in rules.yaml:
- error rules: hits = log lines whose event/error text contains a
  pattern (and, when the rule lists events, whose event is one of
  them). confidence = hits / signal lines (ERROR + WARNING) in the window.
- F2 (latency, no errors): fires only when there are NO error lines
  and p95 latency >= 1000 ms. Suspect = service with the highest
  mean latency. confidence = slow lines / completed lines.
- F8 (latency + timeouts): fires when timeout patterns hit AND
  p95 latency >= 300 ms. confidence = timeout hits / error lines.
Candidates rank by (hits, confidence). A rule with zero hits is
never listed — an empty ranking means "no known signature in this
window", which is itself an answer (check the raw logs, do not
force a fault).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from triage import parser as logparser  # noqa: E402
from triage import store  # noqa: E402


def load_rules(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text())


def _matches(record: dict, rule: dict) -> bool:
    if rule.get("events") and record["event"] not in rule["events"]:
        # F5: the pattern must sit on a charge_failed line (or on a
        # raw Compose line, which has event raw_text).
        if record["event"] != "raw_text":
            return False
    haystack = f"{record['event']} {record['error'] or ''} {record['raw']}".lower()
    return any(p.lower() in haystack for p in rule.get("patterns", []))


def rank(records: list[dict], rules: list[dict], summary: dict) -> list[dict]:
    total_errors = max(1, summary.get("signal_lines", summary["error_lines"]))
    candidates: list[dict] = []
    for rule in rules:
        kind = rule.get("kind", "error")
        if kind == "error":
            hits = [r for r in records if _matches(r, rule)]
            if not hits:
                continue
            first_ts = min((r["ts"] for r in hits if r["ts"]), default=None)
            candidates.append({
                "fault": rule["fault"],
                "service": rule["service"],
                "runbook": rule["runbook"],
                "hits": len(hits),
                "confidence": round(len(hits) / total_errors, 3),
                "first_seen": first_ts.isoformat() if first_ts else None,
                "evidence": [h["raw"] for h in hits[:3]],
                "note": rule.get("note", ""),
            })
        elif kind == "latency_no_errors":
            if summary["error_lines"] != 0:
                continue
            stats = summary["latency_by_service"]
            if not stats or (summary["p95_ms_all"] or 0) < rule["latency_ms_min"]:
                continue
            suspect = max(stats, key=lambda s: stats[s]["mean_ms"])
            slow = sum(
                1 for r in records
                if r["service"] == suspect
                and isinstance(r["latency_ms"], (int, float))
                and r["latency_ms"] >= rule["latency_ms_min"])
            total = sum(s["n"] for s in stats.values())
            candidates.append({
                "fault": rule["fault"],
                "service": suspect,
                "runbook": rule["runbook"],
                "hits": slow,
                "confidence": round(slow / max(1, total), 3),
                "first_seen": None,
                "evidence": [f"p95 latency {summary['p95_ms_all']} ms; "
                             f"{suspect} mean {stats[suspect]['mean_ms']} ms"],
                "note": rule.get("note", ""),
            })
        elif kind == "latency_with_timeouts":
            hits = [r for r in records if _matches(r, rule)]
            if not hits or (summary["p95_ms_all"] or 0) < rule["latency_ms_min"]:
                continue
            first_ts = min((r["ts"] for r in hits if r["ts"]), default=None)
            candidates.append({
                "fault": rule["fault"],
                "service": rule["service"],
                "runbook": rule["runbook"],
                "hits": len(hits),
                "confidence": round(len(hits) / total_errors, 3),
                "first_seen": first_ts.isoformat() if first_ts else None,
                "evidence": [h["raw"] for h in hits[:3]],
                "note": rule.get("note", ""),
            })
    candidates.sort(key=lambda c: (c["hits"], c["confidence"]), reverse=True)
    return candidates


def ticket_summary(top: dict, summary: dict) -> str:
    lines = [
        "--- INCIDENT (ticket-style summary) ---",
        f"Suspected: {top['service']} / {top['fault']} "
        f"(confidence {top['confidence']:.0%}, {top['hits']} matching lines)",
        f"Runbook: {top['runbook']}  (runbooks/{top['runbook']}.md)",
        f"Window: {summary['total_lines']} log lines, "
        f"{summary['error_lines']} errors, p95 latency "
        f"{summary['p95_ms_all']} ms",
        f"Errors by service: {summary['errors_by_service']}",
        "Evidence:",
    ]
    lines += [f"  - {e}" for e in top["evidence"]]
    if top["note"]:
        lines.append(f"Note: {top['note']}")
    lines.append(f"Next step: open runbooks/{top['runbook']}.md and follow "
                 f"its 'How to confirm' commands before fixing anything.")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="triage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="rank causes for a log window")
    a.add_argument("--since", default="10m",
                   help="window, e.g. 10m or 1h (default 10m)")
    a.add_argument("--logs", nargs="+", required=True,
                   help="log files, or - for stdin")
    a.add_argument("--rules", default=None,
                   help="rules file (default triage/rules.yaml)")
    a.add_argument("--record", action="store_true",
                   help="write the top candidate to the incident store")
    a.add_argument("--db-file", default="incidents.db",
                   help="SQLite file when DATABASE_URL is not set")
    args = ap.parse_args(argv)
    if args.cmd != "analyze":
        ap.error("only 'analyze' is implemented")

    since = args.since.strip().lower()
    minutes = float(since[:-1]) * 60 if since.endswith("h") else float(since.rstrip("m"))
    rules_path = Path(args.rules) if args.rules else Path(__file__).resolve().parent / "rules.yaml"
    rules = load_rules(rules_path)
    records = logparser.read_logs(args.logs)
    window = logparser.in_window(records, minutes)
    summary = logparser.summarise(window)
    candidates = rank(window, rules, summary)

    print(f"window: {len(window)}/{len(records)} lines in the last {args.since} "
          f"(anchored at the latest log timestamp)")
    print(f"errors: {summary['error_lines']}  p95 latency: "
          f"{summary['p95_ms_all']} ms")
    if not candidates:
        print("No known fault signature in this window.")
        print("Check the raw logs — do not force a fault from this output.")
        return 0
    print("\nRanked causes (top 3):")
    for i, c in enumerate(candidates[:3], 1):
        print(f"  {i}. {c['service']} / {c['fault']} — {c['hits']} hits, "
              f"confidence {c['confidence']:.0%}, runbook {c['runbook']}")
    print()
    print(ticket_summary(candidates[0], summary))
    if args.record:
        from datetime import datetime, timezone
        conn, dialect = store.connect(sqlite_path=args.db_file)
        started = candidates[0]["first_seen"] or datetime.now(timezone.utc).isoformat()
        iid = store.insert_incident(
            conn, dialect, started_at=started,
            suspected_service=candidates[0]["service"],
            suspected_fault=candidates[0]["fault"],
            confidence=candidates[0]["confidence"],
            runbook_id=candidates[0]["runbook"],
            summary=ticket_summary(candidates[0], summary))
        print(f"\nRecorded as incident #{iid} "
              f"({'Postgres' if dialect == 'postgres' else 'SQLite: ' + args.db_file})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
