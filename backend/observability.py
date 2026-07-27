"""Structured, secret-safe HTTP request observability."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Final, TextIO
from uuid import UUID, uuid4

from backend.config import LogLevel

REQUEST_ID_HEADER: Final = "X-Request-ID"
_REQUEST_EVENT: Final = "http_request"
_SAFE_RECORD_FIELDS: Final = (
    "request_id",
    "method",
    "route",
    "status_code",
    "duration_ms",
)


class JsonRequestFormatter(logging.Formatter):
    """Serialize only the request fields explicitly approved for production logs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": _REQUEST_EVENT,
        }
        for field_name in _SAFE_RECORD_FIELDS:
            payload[field_name] = getattr(record, field_name)
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)


def configure_request_logger(
    log_level: LogLevel,
    *,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Configure the dedicated request logger with one JSON stdout handler."""

    logger = logging.getLogger("opspilot.request")
    logger.disabled = False
    logger.handlers.clear()
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonRequestFormatter())
    logger.addHandler(handler)
    logger.setLevel(log_level)
    logger.propagate = False
    return logger


def resolve_request_id(candidate: str | None) -> str:
    """Accept a canonical UUID request ID or generate a safe replacement."""

    if candidate is not None:
        try:
            return str(UUID(candidate))
        except (ValueError, AttributeError):
            pass
    return str(uuid4())


def route_template(scope: Mapping[str, object]) -> str:
    """Return a framework route template without reflecting an unmatched URL."""

    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) and path.startswith("/") else "<unmatched>"


def log_request(
    logger: logging.Logger,
    *,
    request_id: str,
    method: str,
    route: str,
    status_code: int,
    duration_ms: int,
) -> None:
    """Emit one completed request record containing only safe metadata."""

    logger.info(
        _REQUEST_EVENT,
        extra={
            "request_id": request_id,
            "method": method,
            "route": route,
            "status_code": status_code,
            "duration_ms": duration_ms,
        },
    )
