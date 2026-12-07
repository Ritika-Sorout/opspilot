"""Traffic generator (spec section 1).

Sends ~5 orders per second to the gateway, the way the spec's traffic
generator does, and prints one line per request with its request_id
and status. Run it while the stack is up; stop with Ctrl+C.

Usage:
    python -m traffic.generate [--base-url http://localhost:8000]
                               [--rate 5] [--duration 60]
"""
import argparse
import time

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--rate", type=float, default=5,
                        help="orders per second")
    parser.add_argument("--duration", type=int, default=60,
                        help="seconds to run (0 = forever)")
    args = parser.parse_args()

    interval = 1.0 / args.rate
    sent = ok = 0
    start = time.monotonic()
    n = 0
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        while args.duration == 0 or time.monotonic() - start < args.duration:
            n += 1
            # Alternate items so both stock rows move.
            item = "widget" if n % 2 else "gadget"
            try:
                resp = client.post(f"{args.base_url}/order", json={
                    "item": item, "qty": 1, "amount": 9.99})
                sent += 1
                if resp.status_code == 200:
                    ok += 1
                print(f"{resp.status_code} request_id="
                      f"{resp.headers.get('X-Request-Id')} "
                      f"order={resp.json().get('order_id')}")
            except Exception as exc:  # noqa: BLE001 - generator must not die
                print(f"ERROR {exc}")
            time.sleep(interval)
    print(f"done: {ok}/{sent} orders confirmed")


if __name__ == "__main__":
    main()
