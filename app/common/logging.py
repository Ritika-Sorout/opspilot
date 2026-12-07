"""Shared JSON logging for OpsPilot services (spec section 1).

Every log line is one JSON object on stdout with exactly these fields:
    ts, service, level, request_id, event, error, latency_ms

- ts: UTC ISO-8601 timestamp
- service: the service name (gateway / orders / inventory / payments)
- level: INFO / WARNING / ERROR
- request_id: the id carried across all four services for one order.
  Empty string when a line is not part of a request (e.g. startup).
- event: short machine-readable name, e.g. order_received
- error: null, or the error text when something failed
- latency_ms: null, or how long the request took, on the *_completed line

Nothing else is logged. No print() calls anywhere in the services.
"""
import json
import logging
import sys
from datetime import datetime, timezone

# One logger per service; the handler writes JSON to stdout so that
# `docker compose logs` and the CloudWatch agent (Week 2) both see it.
def get_logger(service: str) -> logging.Logger:
    logger = logging.getLogger(service)
    if logger.handlers:
        return logger
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter(service))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


class _JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        # Extra fields are passed via logger.info(..., extra={...}).
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "service": self.service,
            "level": record.levelname,
            "request_id": getattr(record, "request_id", ""),
            "event": getattr(record, "event", record.getMessage()),
            "error": getattr(record, "error", None),
            "latency_ms": getattr(record, "latency_ms", None),
        }
        return json.dumps(payload)


def log(logger: logging.Logger, level: str, event: str, request_id: str = "",
        error: str | None = None, latency_ms: float | None = None) -> None:
    """One-line helper so call sites never build the dict by hand."""
    fn = {"INFO": logger.info, "WARNING": logger.warning,
          "ERROR": logger.error}[level]
    fn(event, extra={"event": event, "request_id": request_id,
                     "error": error, "latency_ms": latency_ms})
