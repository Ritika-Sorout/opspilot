"""Gateway — the front door (spec section 1).

- GET  /health     -> {"status": "ok", "service": "gateway"}
- POST /order     -> forwards the whole body to the orders service,
                     returns whatever orders returns, same request_id.

The gateway owns no business logic and no database. Its only job is
to be the single entry point, mint the request_id when the client did
not supply one, and pass it on.
"""
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.common.http import RequestIdMiddleware, downstream_client
from app.common.logging import get_logger, log

SERVICE = "gateway"
logger = get_logger(SERVICE)
app = FastAPI(title="opspilot-gateway")
app.add_middleware(RequestIdMiddleware, logger=logger, service=SERVICE)

ORDERS_URL = os.environ.get("ORDERS_URL", "http://orders:8000")


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE}


@app.post("/order")
async def create_order(request: Request):
    request_id = request.state.request_id
    body = await request.json()
    log(logger, "INFO", "order_received", request_id=request_id)
    async with downstream_client(request_id) as client:
        resp = await client.post(f"{ORDERS_URL}/order", json=body)
    log(logger, "INFO", "order_forwarded", request_id=request_id)
    return JSONResponse(status_code=resp.status_code, content=resp.json())
