"""CascadeRCA-lite — temporal cascade root-cause ranking for OpsPilot logs.

Idea (a lightweight multivariate Hawkes-process view): when a fault starts
in one service, its error events *excite* error events in downstream
services a short time later. A service whose events are repeatedly followed
by other services' events — with an exponentially decaying kernel over the
delay — is the likely origin of the cascade. A service that only reacts
(errors after everyone else, excites nobody) ranks low, and an isolated
service (errors nobody follows) ranks near zero.

This is the live hook described in the OpsPilot + CascadeRCA spec (Week 4):
`rank_root_cause(events_by_service)` ranks services by total outgoing
excitation. It is intentionally dependency-free (pure stdlib) and
deterministic. The full offline evaluation on the RCAEval RE1-OB benchmark
(125 cases, against a reproduced BARO baseline) is separate work and is
NOT claimed here — see README "Limitations".

Usage:
    from cascade.ranker import rank_root_cause, events_from_records
    ranked = rank_root_cause(events_by_service)   # [(service, score), ...]
"""
from __future__ import annotations

import math
from datetime import datetime


def events_from_records(records, levels=("ERROR", "WARNING")):
    """Group parsed OpsPilot log records into {service: [epoch_seconds]}.

    `records` are dicts as produced by triage.parser.parse_line, with a
    parsed `dt` (datetime) or an ISO `ts` string.
    """
    out: dict[str, list[float]] = {}
    for r in records:
        if r.get("level") not in levels:
            continue
        svc = r.get("service")
        if not svc:
            continue
        dt = r.get("dt")
        if dt is None and r.get("ts"):
            dt = datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00"))
        if dt is None:
            continue
        out.setdefault(svc, []).append(dt.timestamp())
    for svc in out:
        out[svc].sort()
    return out


def excitation_matrix(events_by_service, tau: float = 120.0,
                      window: float = 600.0):
    """A[i][j] = mean over i's events of sum of exp(-(s-t)/tau) for j's
    events s in (t, t+window]. Normalising by i's event count stops a
    merely busy service from winning on volume alone."""
    services = sorted(events_by_service)
    A = {i: {j: 0.0 for j in services} for i in services}
    for i in services:
        src = events_by_service[i]
        if not src:
            continue
        for j in services:
            if i == j:
                continue
            total = 0.0
            dst = events_by_service[j]
            for t in src:
                for s in dst:
                    d = s - t
                    if d <= 0:
                        continue
                    if d > window:
                        break
                    total += math.exp(-d / tau)
            A[i][j] = total / len(src)
    return A


def rank_root_cause(events_by_service, tau: float = 120.0,
                    window: float = 600.0):
    """Rank services by outgoing excitation (row sums of the matrix).

    Returns [(service, score), ...], highest first. Services with no
    error events score 0.0.
    """
    A = excitation_matrix(events_by_service, tau=tau, window=window)
    scores = {i: sum(A[i][j] for j in A[i] if j != i) for i in A}
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
