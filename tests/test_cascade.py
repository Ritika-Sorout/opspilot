"""Cascade ranker tests — synthetic cascades with known origins.

Run: python -m tests.test_cascade   (exit 0 = pass)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cascade.ranker import rank_root_cause


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        raise AssertionError(name)


def main():
    # F4-style cascade: inventory fails first, orders follow, gateway last.
    events = {
        "inventory": [0, 10, 20, 30],
        "orders": [15, 25, 35, 45],
        "gateway": [30, 40, 50, 60],
        "payments": [900],  # isolated, long after — should rank last
    }
    ranked = rank_root_cause(events)
    check("cascade: origin ranked first", ranked[0][0] == "inventory",
          f"({ranked})")
    check("cascade: isolated service ranked last",
          ranked[-1][0] == "payments", f"({ranked})")
    check("cascade: reactor ranks below origin",
          dict(ranked)["gateway"] < dict(ranked)["inventory"])

    # No cascade: simultaneous independent errors — scores near-equal, no
    # runaway winner (max/min ratio small when all have events).
    flat = {"a": [0, 100], "b": [0, 100], "c": [0, 100]}
    r2 = dict(rank_root_cause(flat))
    check("cascade: symmetric case stays symmetric",
          abs(r2["a"] - r2["b"]) < 1e-9 and abs(r2["b"] - r2["c"]) < 1e-9,
          f"({r2})")

    # Empty / single service edge cases do not crash.
    check("cascade: empty input", rank_root_cause({}) == [])
    check("cascade: single service",
          rank_root_cause({"orders": [1, 2, 3]}) == [("orders", 0.0)])
    print("CASCADE TESTS PASSED")


if __name__ == "__main__":
    main()
