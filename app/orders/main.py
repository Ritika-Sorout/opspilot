"""Orders — the orchestrator (spec section 1).

- GET  /health     -> {"status": "ok", "service": "orders"}
- POST /order     -> {item, qty, amount}
    1. inventory POST /reserve {item, qty}   (holds the stock)
    2. payments  POST /charge  {amount}      (takes the money)
    3. insert the order row (status "confirmed") and return its id.
  If step 1 or 2 fails, no order row is written and the error is
  returned with the same request_id, so the failure is traceable.

Orders is the only service that calls two others — that is why the
request_id chain matters: one order shows up in four services' logs.
"""
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.common import db
from app.common.http import RequestIdMiddleware, downstream_client
from app.common.logging import get_logger, log

SERVICE = "orders"
logger = get_logger(SERVICE)
app = FastAPI(title="opspilot-orders")
app.add_middleware(RequestIdMiddleware, logger=logger, service=SERVICE)

INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory:8000")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8000")


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE}


@app.post("/order")
async def create_order(request: Request):
    request_id = request.state.request_id
    body = await request.json()
    item, qty, amount = body["item"], int(body["qty"]), float(body["amount"])
    log(logger, "INFO", "order_received", request_id=request_id)

    async with downstream_client(request_id) as client:
        reserve = await client.post(
            f"{INVENTORY_URL}/reserve", json={"item": item, "qty": qty})
        if reserve.status_code != 200:
            log(logger, "ERROR", "reserve_failed", request_id=request_id,
                error=reserve.text)
            return JSONResponse(status_code=502,
                                content={"error": "inventory reserve failed",
                                         "request_id": request_id})
        log(logger, "INFO", "reserve_ok", request_id=request_id)

        charge = await client.post(
            f"{PAYMENTS_URL}/charge", json={"amount": amount})
        if charge.status_code != 200:
            log(logger, "ERROR", "charge_failed", request_id=request_id,
                error=charge.text)
            return JSONResponse(status_code=502,
                                content={"error": "payment charge failed",
                                         "request_id": request_id})
        log(logger, "INFO", "charge_ok", request_id=request_id)

    order_id = db.insert("orders", {
        "item": item, "qty": qty, "amount": amount,
        "status": "confirmed", "request_id": request_id,
    })
    log(logger, "INFO", "order_confirmed", request_id=request_id)
    return {"order_id": order_id, "status": "confirmed",
            "request_id": request_id}
