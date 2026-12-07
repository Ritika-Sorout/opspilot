"""Inventory — stock holder (spec section 1).

- GET  /health      -> {"status": "ok", "service": "inventory"}
- POST /reserve    -> {item, qty}: subtract qty from stock if enough
  remains, else 409 "insufficient stock". Returns the remaining qty.
- GET  /stock/{item} -> current qty (used by the traffic generator
  check and by Week 2 fault F1/F4 verification).

Stock is seeded by db/init.sql (widget: 100, gadget: 50). The update
is a single SQL statement with a `qty >=` guard, so two concurrent
reserves cannot oversell the same stock.

Week 2 fault F4 (DB connection exhaustion) is implemented here, as
the spec (section 2, fault table) defines it: "a debug flag that
leaks connections in inventory". It is OFF unless the environment
variable OPSPILOT_FAULT_F4_LEAK_CONN is set to "1" by the Week 2
override file (opspilot-week2/faults/F4/). Each /reserve then opens
one extra Postgres connection that is deliberately never closed, and
logs a WARNING `fault_f4_connection_leaked` line. Postgres defaults
to 100 connections, so after ~99 leaked connections new connects
fail with "sorry, too many clients already" (the real Postgres FATAL text) and /reserve returns 503 with an
ERROR `reserve_failed` log line. Restarting the inventory container
closes the leaked connections — that is the F4 revert. Never set
this flag outside a fault run.
"""
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.common import db
from app.common.http import RequestIdMiddleware
from app.common.logging import get_logger, log

SERVICE = "inventory"
logger = get_logger(SERVICE)
app = FastAPI(title="opspilot-inventory")
app.add_middleware(RequestIdMiddleware, logger=logger, service=SERVICE)

# Week 2 fault F4 — off by default. See the module docstring.
_F4_LEAK_CONN = os.environ.get("OPSPILOT_FAULT_F4_LEAK_CONN", "") == "1"
_F4_LEAKED: list = []


def _maybe_leak_f4(request_id: str) -> None:
    if not _F4_LEAK_CONN:
        return
    _F4_LEAKED.append(db.connect())  # Deliberately never closed (F4).
    log(logger, "WARNING", "fault_f4_connection_leaked",
        request_id=request_id,
        error=f"leaked_connections={len(_F4_LEAKED)}")


class ReserveRequest(BaseModel):
    item: str
    qty: int


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE}


@app.get("/stock/{item}")
def stock(item: str):
    row = db.fetch_one("SELECT qty FROM stock WHERE item = %s", (item,))
    if row is None:
        return JSONResponse(status_code=404,
                            content={"error": "unknown item"})
    return {"item": item, "qty": row["qty"]}


@app.post("/reserve")
def reserve(body: ReserveRequest, request: Request):
    request_id = request.state.request_id
    log(logger, "INFO", "reserve_received", request_id=request_id)
    try:
        conn = db.connect()
    except Exception as exc:  # e.g. F4: "sorry, too many clients already"
        log(logger, "ERROR", "reserve_failed", request_id=request_id,
            error=str(exc))
        return JSONResponse(status_code=503,
                            content={"error": "database unavailable",
                                     "request_id": request_id})
    try:
        _maybe_leak_f4(request_id)  # Week 2 fault F4; no-op unless flagged on.
    except Exception as exc:  # the leak itself hit "too many clients already"
        log(logger, "ERROR", "reserve_failed", request_id=request_id,
            error=str(exc))
        conn.close()
        return JSONResponse(status_code=503,
                            content={"error": "database unavailable",
                                     "request_id": request_id})
    try:
        with conn.cursor() as cur:
            # One atomic statement: only subtract when enough stock exists.
            cur.execute(
                "UPDATE stock SET qty = qty - %s "
                "WHERE item = %s AND qty >= %s RETURNING qty",
                (body.qty, body.item, body.qty))
            updated = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    if updated is None:
        log(logger, "WARNING", "insufficient_stock", request_id=request_id)
        return JSONResponse(status_code=409,
                            content={"error": "insufficient stock",
                                     "request_id": request_id})
    log(logger, "INFO", "reserve_ok", request_id=request_id)
    return {"item": body.item, "remaining": updated[0],
            "request_id": request_id}
