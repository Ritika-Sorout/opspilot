"""OpsPilot triage benchmark — local, reproducible, honest scope.

Runs the Week 3 triage engine against the 8 per-fault log fixtures used
by tests.test_week3 (synthetic logs in the real Week 1 JSON format),
5 trials each, and writes benchmarks/results.csv with:
  fault, expected_service, top1_fault, top1_service, top3_hit,
  confidence, median_triage_ms

Scope, stated plainly (see methodology.md): this measures triage
accuracy and triage runtime on fixtures in a local test environment.
It is NOT the Week 5 EC2 benchmark (time-to-detect from CloudWatch
alarms, manual-vs-triage time-to-root-cause on the live system) —
those numbers do not exist yet and are not estimated here.

Run: python -m benchmarks.benchmark
"""
import csv
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.test_week3 import fixtures, EXPECTED  # noqa: E402
from triage import parser as logparser  # noqa: E402
from triage.analyze import load_rules, rank  # noqa: E402

TRIALS = 5


def main():
    rules = load_rules(ROOT / "triage" / "rules.yaml")
    rows = []
    for fault, lines in sorted(fixtures().items()):
        records = [logparser.parse_line(l) for l in lines]
        window = logparser.in_window(records, 60)
        summary = logparser.summarise(window)
        times = []
        ranked = []
        for _ in range(TRIALS):
            t0 = time.perf_counter()
            ranked = rank(window, rules, summary)
            times.append((time.perf_counter() - t0) * 1000)
        top1 = ranked[0] if ranked else {}
        rows.append({
            "fault": fault,
            "expected_service": EXPECTED[fault],
            "top1_fault": top1.get("fault", ""),
            "top1_service": top1.get("service", ""),
            "top3_hit": any(c["fault"] == fault for c in ranked[:3]),
            "confidence": f"{top1.get('confidence', 0):.2f}",
            "median_triage_ms": f"{statistics.median(times):.2f}",
        })
    out = ROOT / "benchmarks" / "results.csv"
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    top1 = sum(r["top1_fault"] == r["fault"] for r in rows)
    top3 = sum(r["top3_hit"] for r in rows)
    print(f"wrote {out}")
    print(f"top-1 {top1}/8, top-3 {top3}/8, "
          f"median triage time "
          f"{statistics.median(float(r['median_triage_ms']) for r in rows):.2f} ms")


if __name__ == "__main__":
    main()
