"""Shared request helpers for OpsPilot services (spec section 1).

Two rules, used identically by all four services:
1. request_id: read from the incoming X-Request-Id header if present,
   otherwise generate one (uuid4 hex). It is returned in every response
   header and passed downstream in every internal call, so one order can
   be traced across gateway -> orders -> inventory/payments in the logs.
2. Timing: the middleware stamps the start time; each service logs one
   *_completed line with latency_ms when a request finishes.
"""
import time
import uuid

import httpx
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

REQUEST_ID_HEADER = "X-Request-Id"


def get_or_make_request_id(request: Request) -> str:
    incoming = request.headers.get(REQUEST_ID_HEADER)
    return incoming if incoming else uuid.uuid4().hex


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach request_id + timing to every request; log one completed line."""

    def __init__(self, app, logger, service: str):
        super().__init__(app)
        self.logger = logger
        self.service = service

    async def dispatch(self, request: Request, call_next):
        request_id = get_or_make_request_id(request)
        request.state.request_id = request_id
        start = time.monotonic()
        response = await call_next(request)
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        # One completed line per request; the handler functions log the
        # business events (order_received, reserve_called, ...) themselves.
        from app.common.logging import log
        log(self.logger, "INFO", f"{self.service}_request_completed",
            request_id=request_id, latency_ms=latency_ms)
        return response


def downstream_client(request_id: str) -> httpx.AsyncClient:
    """httpx client that always forwards the request_id downstream.
    trust_env=False: internal service-to-service calls (orders:8000
    etc.) must never go through an HTTP proxy from the environment."""
    return httpx.AsyncClient(
        headers={REQUEST_ID_HEADER: request_id}, timeout=10.0,
        trust_env=False)
