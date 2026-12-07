"""OpsPilot Week 3 — log parser (spec section 4).

Reads JSON log lines (the Week 1 format: ts, service, level,
request_id, event, error, latency_ms) plus plain-text Compose output
(F6 leaves no app logs), and groups them by service and error
signature for a time window.

The window is anchored at the LATEST timestamp found in the logs,
not at wall-clock time: fixtures and log files collected from EC2 are
usually hours old, and anchoring at "now" would return an empty
window. Pass --since 10m and the parser keeps lines with
ts >= latest_ts - 10 minutes. Lines with no timestamp (Compose
output) are always kept — they are rare and only exist when a
service failed to start.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path


def parse_ts(value):
    """Parse an ISO-8601 timestamp; return None when unparseable."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_line(line: str) -> dict:
    """One log line -> a normalised record.

    JSON lines keep their fields. Anything else becomes a record
    with service "" and the whole line as its error text, so F6's
    Compose output ("port is already allocated") is still matchable.
    """
    line = line.rstrip("\n")
    try:
        obj = json.loads(line)
        if isinstance(obj, dict):
            return {
                "ts": parse_ts(obj.get("ts")),
                "service": str(obj.get("service") or ""),
                "level": str(obj.get("level") or ""),
                "request_id": str(obj.get("request_id") or ""),
                "event": str(obj.get("event") or ""),
                "error": obj.get("error"),
                "latency_ms": obj.get("latency_ms"),
                "raw": line,
            }
    except json.JSONDecodeError:
        pass
    return {
        "ts": None,
        "service": "",
        "level": "ERROR",
        "request_id": "",
        "event": "raw_text",
        "error": line,
        "latency_ms": None,
        "raw": line,
    }


def read_logs(paths) -> list[dict]:
    """Read every log file (or '-' for stdin) into records."""
    records = []
    for path in paths:
        if path == "-":
            import sys
            lines = sys.stdin.read().splitlines()
        else:
            lines = Path(path).read_text().splitlines()
        for line in lines:
            if line.strip():
                records.append(parse_line(line))
    return records


def in_window(records: list[dict], since_minutes: float) -> list[dict]:
    """Keep records inside the window anchored at the latest ts."""
    dated = [r for r in records if r["ts"] is not None]
    if not dated:
        return list(records)
    latest = max(r["ts"] for r in dated)
    cutoff = latest - timedelta(minutes=since_minutes)
    return [r for r in records if r["ts"] is None or r["ts"] >= cutoff]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = math.ceil(pct / 100 * len(ordered)) - 1
    return ordered[max(0, min(idx, len(ordered) - 1))]


def summarise(records: list[dict]) -> dict:
    """Per-service error counts, counts by minute, latency stats."""
    errors = [r for r in records if r["level"] == "ERROR"]
    signal = [r for r in records if r["level"] in ("ERROR", "WARNING")]
    by_service = Counter(r["service"] or "(unknown)" for r in errors)
    by_minute: dict[str, Counter] = defaultdict(Counter)
    for r in errors:
        minute = r["ts"].strftime("%H:%M") if r["ts"] else "no-ts"
        by_minute[minute][r["service"] or "(unknown)"] += 1
    latencies: dict[str, list[float]] = defaultdict(list)
    for r in records:
        if isinstance(r["latency_ms"], (int, float)):
            latencies[r["service"] or "(unknown)"].append(float(r["latency_ms"]))
    latency_stats = {}
    for svc, vals in latencies.items():
        latency_stats[svc] = {
            "n": len(vals),
            "mean_ms": round(sum(vals) / len(vals), 1),
            "p95_ms": _percentile(vals, 95),
        }
    all_lat = [v for vals in latencies.values() for v in vals]
    return {
        "total_lines": len(records),
        "error_lines": len(errors),
        # Signal lines (ERROR + WARNING) are the confidence
        # denominator: several rules fire on WARNING lines too
        # (F3/F4 leak warnings), so dividing by errors alone
        # could exceed 100%.
        "signal_lines": len(signal),
        "errors_by_service": dict(by_service),
        "errors_by_minute": {m: dict(c) for m, c in sorted(by_minute.items())},
        "latency_by_service": latency_stats,
        "p95_ms_all": _percentile(all_lat, 95),
        "services_seen": sorted({r["service"] for r in records if r["service"]}),
    }
