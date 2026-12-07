"""OpsPilot incident report — one self-contained HTML page per incident.

Reads a log file (Week 1 JSON format), runs the triage ranking, and writes
a single HTML file (no external assets) with:
  - the ranked root-cause list with confidence and the linked runbook
  - per-service error/warning counts
  - an inline-SVG timeline of error events per minute
  - the cascade ranking (cascade.ranker) over the same window

Usage:
    python -m triage.report --logs app.log --out report.html
"""
from __future__ import annotations

import argparse
import html
from collections import Counter, defaultdict
from pathlib import Path

from triage import parser as logparser
from triage.analyze import load_rules, rank
from cascade.ranker import events_from_records, rank_root_cause

ROOT = Path(__file__).resolve().parent.parent


def build_html(records, ranked, cascade, summary):
    counts = Counter()
    per_minute = defaultdict(int)
    for r in records:
        if r.get("level") in ("ERROR", "WARNING"):
            counts[r.get("service", "?")] += 1
            if r.get("dt") is not None:
                per_minute[r["dt"].strftime("%H:%M")] += 1
    minutes = sorted(per_minute)
    maxv = max(per_minute.values(), default=1)
    bars = "".join(
        f'<rect x="{i * 22 + 4}" y="{110 - per_minute[m] / maxv * 100:.0f}" '
        f'width="16" height="{per_minute[m] / maxv * 100:.0f}" '
        f'fill="#c0392b"><title>{m}: {per_minute[m]}</title></rect>'
        for i, m in enumerate(minutes))
    width = max(120, len(minutes) * 22 + 8)
    rows = "".join(
        f"<tr><td>{i + 1}</td><td>{html.escape(c['fault'])}</td>"
        f"<td>{html.escape(c['service'])}</td>"
        f"<td>{c['confidence']:.0%}</td>"
        f"<td>{html.escape(c.get('runbook', ''))}</td></tr>"
        for i, c in enumerate(ranked[:3])) or \
        "<tr><td colspan='5'>No signature matched</td></tr>"
    casc = "".join(
        f"<tr><td>{html.escape(s)}</td><td>{v:.3f}</td></tr>"
        for s, v in cascade) or "<tr><td colspan='2'>No error events</td></tr>"
    svc = "".join(
        f"<tr><td>{html.escape(s)}</td><td>{n}</td></tr>"
        for s, n in counts.most_common()) or \
        "<tr><td colspan='2'>None</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>OpsPilot incident report</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;color:#222}}
table{{border-collapse:collapse;margin:1rem 0}}td,th{{border:1px solid #ccc;
padding:.35rem .7rem}}h2{{margin-top:2rem}}</style></head><body>
<h1>OpsPilot incident report</h1>
<h2>Ranked root causes (triage)</h2>
<table><tr><th>#</th><th>Fault</th><th>Service</th><th>Confidence</th>
<th>Runbook</th></tr>{rows}</table>
<h2>Cascade ranking (outgoing excitation)</h2>
<table><tr><th>Service</th><th>Score</th></tr>{casc}</table>
<h2>Error / warning counts by service</h2>
<table><tr><th>Service</th><th>Count</th></tr>{svc}</table>
<h2>Error timeline (events per minute)</h2>
<svg width="{width}" height="120" style="background:#fafafa">{bars}</svg>
</body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", default="60m")
    args = ap.parse_args()
    minutes = int(args.since.rstrip("m")) if args.since.endswith("m") else 60
    raw = Path(args.logs).read_text().splitlines()
    records = [logparser.parse_line(l) for l in raw if l.strip()]
    window = logparser.in_window(records, minutes)
    summary = logparser.summarise(window)
    rules = load_rules(ROOT / "triage" / "rules.yaml")
    ranked = rank(window, rules, summary)
    cascade = rank_root_cause(events_from_records(window))
    Path(args.out).write_text(build_html(window, ranked, cascade, summary))
    top = ranked[0] if ranked else None
    print(f"wrote {args.out} "
          f"(top cause: {top['fault']}/{top['service']} "
          f"{top['confidence']:.0%})" if top else f"wrote {args.out}")


if __name__ == "__main__":
    main()
