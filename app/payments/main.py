"""Payments — money taker (spec section 1).

- GET  /health     -> {"status": "ok", "service": "payments"}
- POST /charge    -> {amount}: records the charge in the payments
  ledger (status "charged") and returns its id. No real money moves —
  this is a test service; the ledger row is the audit trail.

A `?fail=1` query flag is NOT included: Week 2 fault injection must
come from the fault scripts, not from a backdoor in the service.

Week 2 fault F3 (memory leak / OOM) is the one exception, and it is
deliberate: the spec (section 2, fault table) defines F3 as "a debug
flag that grows memory in payments". It is OFF unless the environment
variable OPSPILOT_FAULT_F3_MB_PER_CHARGE is set to a positive number
by the Week 2 override file (opspilot-week2/faults/F3/). Each /charge
then holds that many extra MB in a module-level list that is never
freed, and logs a WARNING `fault_f3_memory_growth` line with the
running total. With the Compose 512 MB limit, ~50 charges at 10 MB
each push the container toward an OOM kill. Never set this flag
outside a fault run.
"""
import os
import resource

from fastapi import FastAPI, Request
from pydantic import BaseModel

from app.common import db
from app.common.http import RequestIdMiddleware
from app.common.logging import get_logger, log

SERVICE = "payments"
logger = get_logger(SERVICE)
app = FastAPI(title="opspilot-payments")
app.add_middleware(RequestIdMiddleware, logger=logger, service=SERVICE)

# Week 2 fault F3 — off by default. See the module docstring.
_F3_MB_PER_CHARGE = int(os.environ.get(
    "OPSPILOT_FAULT_F3_MB_PER_CHARGE", "0"))
_F3_LEAKED: list[bytes] = []


def _maybe_leak_f3(request_id: str) -> None:
    if _F3_MB_PER_CHARGE <= 0:
        return
    _F3_LEAKED.append(b"x" * (_F3_MB_PER_CHARGE * 1024 * 1024))
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    log(logger, "WARNING", "fault_f3_memory_growth",
        request_id=request_id,
        error=f"leaked_mb_total={len(_F3_LEAKED) * _F3_MB_PER_CHARGE} "
              f"rss_mb={rss_mb:.1f}")


class ChargeRequest(BaseModel):
    amount: float


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE}


@app.post("/charge")
def charge(body: ChargeRequest, request: Request):
    request_id = request.state.request_id
    log(logger, "INFO", "charge_received", request_id=request_id)
    _maybe_leak_f3(request_id)  # Week 2 fault F3; no-op unless flagged on.
    payment_id = db.insert("payments", {
        "amount": body.amount, "status": "charged",
        "request_id": request_id,
    })
    log(logger, "INFO", "charge_ok", request_id=request_id)
    return {"payment_id": payment_id, "status": "charged",
            "request_id": request_id}
