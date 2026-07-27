"""Secret-safe structured request logging tests."""

from __future__ import annotations

import io
import json
import logging
from uuid import UUID

from backend.main import create_app
from backend.observability import configure_request_logger
from tests.api_client import ApiClient


def _logged_events(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_configure_request_logger_reenables_named_logger() -> None:
    logger = logging.getLogger("opspilot.request")
    logger.disabled = True

    configured = configure_request_logger("INFO", stream=io.StringIO())

    assert configured.disabled is False


def test_request_log_is_json_with_correlated_safe_fields() -> None:
    stream = io.StringIO()
    logger = configure_request_logger("INFO", stream=stream)
    client = ApiClient(create_app(request_logger=logger))
    request_id = "5f2e7b0d-b620-4af5-883f-4b7aa63802b3"

    response = client.get("/health/live", headers={"X-Request-ID": request_id})

    assert response.headers["X-Request-ID"] == request_id
    events = _logged_events(stream)
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "http_request"
    assert event["request_id"] == request_id
    assert event["method"] == "GET"
    assert event["route"] == "/health/live"
    assert event["status_code"] == 200
    assert isinstance(event["duration_ms"], int)
    assert set(event) == {
        "duration_ms",
        "event",
        "level",
        "method",
        "request_id",
        "route",
        "status_code",
        "timestamp",
    }


def test_request_log_excludes_headers_query_strings_and_bodies() -> None:
    stream = io.StringIO()
    logger = configure_request_logger("INFO", stream=stream)
    client = ApiClient(create_app(request_logger=logger))
    sentinels = {
        "path": "PATH-SECRET",
        "query": "QUERY-SECRET",
        "header": "HEADER-SECRET",
        "body": "BODY-SECRET",
        "request_id": "REQUEST-ID-SECRET",
    }

    response = client.post(
        f"/api/tickets?token={sentinels['query']}",
        headers={
            "Authorization": f"Bearer {sentinels['header']}",
            "X-Request-ID": sentinels["request_id"],
        },
        json={
            "title": "Log redaction",
            "description": sentinels["body"],
            "requester": "security@example.test",
        },
    )
    missing = client.get(f"/{sentinels['path']}")

    assert response.status_code == 201
    assert missing.status_code == 404
    rendered = stream.getvalue()
    assert all(secret not in rendered for secret in sentinels.values())
    events = _logged_events(stream)
    assert events[0]["route"] == "/api/tickets"
    assert events[1]["route"] == "<unmatched>"
    assert UUID(str(events[0]["request_id"]))


def test_invalid_request_id_is_replaced_and_response_is_correlated() -> None:
    stream = io.StringIO()
    logger = configure_request_logger("INFO", stream=stream)
    client = ApiClient(create_app(request_logger=logger))

    response = client.get("/health/live", headers={"X-Request-ID": "not-a-uuid"})

    generated = response.headers["X-Request-ID"]
    assert str(UUID(generated)) == generated
    assert _logged_events(stream)[0]["request_id"] == generated
