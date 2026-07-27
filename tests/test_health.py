"""Independent liveness and database-aware readiness tests."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from backend.api.repository import TicketRepository
from backend.config import Settings
from backend.database import create_all, create_engine_and_session_factory
from backend.main import create_app
from backend.models.domain import Ticket
from tests.api_client import ApiClient


class UnavailableRepository(TicketRepository):
    def create(self, ticket: Ticket) -> Ticket:
        raise AssertionError("not used")

    def get(self, ticket_id: UUID) -> Ticket | None:
        raise AssertionError("not used")

    def list_all(self) -> list[Ticket]:
        raise AssertionError("not used")

    def health(self) -> None:
        raise RuntimeError("credential=DATABASE-SECRET")


def test_liveness_does_not_call_unavailable_dependency() -> None:
    client = ApiClient(create_app(ticket_repo=UnavailableRepository()))

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "live"}


def test_readiness_fails_without_disclosing_dependency_error() -> None:
    client = ApiClient(create_app(ticket_repo=UnavailableRepository()))

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert "DATABASE-SECRET" not in response.text
    assert response.json() == {
        "code": "not_ready",
        "message": "Ticket storage is unavailable",
        "details": None,
    }


def test_readiness_executes_configured_database_connectivity_check(tmp_path: Path) -> None:
    database_path = tmp_path / "health.db"
    database_url = f"sqlite:///{database_path}"
    engine, _ = create_engine_and_session_factory(database_url)
    create_all(engine)
    engine.dispose()
    app = create_app(settings=Settings(database_url=database_url))
    client = ApiClient(app)
    try:
        response = client.get("/health/ready")
    finally:
        app.state.database_engine.dispose()

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_openapi_reports_phase_runtime_version() -> None:
    response = ApiClient(create_app()).get("/api/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["version"] == "0.8.0"
