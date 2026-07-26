"""Comprehensive API tests for OpsPilot FastAPI endpoints."""

from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.api.approval_schemas import ApproverIdentity
from backend.config import Settings
from backend.database import DuplicateTicketError
from backend.main import create_app
from backend.models.domain import Ticket
from backend.models.enums import ApprovalLevel, ApprovalStatus, IncidentCategory, Severity
from backend.tools import ApprovalGate, build_default_registry
from simulator import FAULT_SCENARIOS, Simulator
from tests.api_client import ApiClient


class ConflictingTicketRepository:
    """Repository double that exercises the API's durable uniqueness boundary."""

    def create(self, ticket: Ticket) -> Ticket:
        raise DuplicateTicketError(f"duplicate: {ticket.id}")

    def get(self, ticket_id: UUID) -> Ticket | None:
        del ticket_id
        return None

    def list_all(self) -> list[Ticket]:
        return []

    def health(self) -> None:
        return None


class UnhealthyTicketRepository(ConflictingTicketRepository):
    def health(self) -> None:
        raise RuntimeError("database unavailable")


def test_health_endpoints() -> None:
    app = create_app()
    client = ApiClient(app)

    live_res = client.get("/health/live")
    assert live_res.status_code == 200
    assert live_res.json() == {"status": "live"}

    ready_res = client.get("/health/ready")
    assert ready_res.status_code == 200
    assert ready_res.json() == {"status": "ready"}


def test_readiness_fails_closed_when_storage_is_unavailable() -> None:
    client = ApiClient(create_app(ticket_repo=UnhealthyTicketRepository()))

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "code": "not_ready",
        "message": "Ticket storage is unavailable",
        "details": None,
    }


def test_ticket_create_list_get_and_validation() -> None:
    app = create_app()
    client = ApiClient(app)

    # 1. Create ticket
    payload = {
        "title": "Database unreachable",
        "description": "App cannot connect to primary DB",
        "requester": "ops-lead@example.test",
        "severity": Severity.HIGH,
        "category": IncidentCategory.DATABASE_CONNECTION_FAILURE,
    }
    create_res = client.post("/api/tickets", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()
    ticket_id = created["id"]
    assert created["title"] == payload["title"]
    assert created["status"] == "new"

    # 2. Get ticket by ID
    get_res = client.get(f"/api/tickets/{ticket_id}")
    assert get_res.status_code == 200
    fetched = get_res.json()
    assert fetched["id"] == ticket_id
    assert fetched["title"] == payload["title"]

    # 3. List tickets
    list_res = client.get("/api/tickets")
    assert list_res.status_code == 200
    tickets = list_res.json()
    assert isinstance(tickets, list)
    assert any(t["id"] == ticket_id for t in tickets)

    # 4. Strict validation - unknown fields rejected
    invalid_payload = {**payload, "unwanted_extra": "rejected"}
    invalid_res = client.post("/api/tickets", json=invalid_payload)
    assert invalid_res.status_code == 422
    err = invalid_res.json()
    assert err["code"] == "validation_error"

    # 5. Strict validation - empty title rejected
    empty_payload = {**payload, "title": ""}
    empty_res = client.post("/api/tickets", json=empty_payload)
    assert empty_res.status_code == 422


def test_not_found_error_shape() -> None:
    app = create_app()
    client = ApiClient(app)

    fake_id = "00000000-0000-4000-8000-999999999999"
    res = client.get(f"/api/tickets/{fake_id}")
    assert res.status_code == 404
    body = res.json()
    assert "code" in body
    assert "message" in body
    assert "details" in body
    assert body["code"] == "not_found"
    assert fake_id in body["message"]


def test_ticket_conflict_has_stable_public_error() -> None:
    app = create_app(ticket_repo=ConflictingTicketRepository())
    client = ApiClient(app)

    response = client.post(
        "/api/tickets",
        json={
            "title": "Duplicate ticket",
            "description": "Repository detects a uniqueness collision.",
            "requester": "ops@example.test",
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "ticket_conflict",
        "message": "A ticket with that identifier already exists",
        "details": None,
    }


def test_application_factory_integrates_authenticated_approval_router() -> None:
    gate = ApprovalGate()
    spec = build_default_registry().get("restart_service")
    approval = gate.request(
        ticket_id=uuid4(),
        spec=spec,
        payload=spec.input_model.model_validate(
            {"asset_id": uuid4(), "service_name": "mssqlserver"}
        ),
        state_revision=1,
        requested_by="remediator-agent",
        reason="Evidence supports restarting the stopped service",
    )
    app = create_app(
        approval_gate=gate,
        approver_tokens={
            "operator-token-1234": ApproverIdentity(
                actor_id="operator@example.test",
                approval_level=ApprovalLevel.OPERATOR,
            )
        },
    )
    client = ApiClient(app)

    response = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers={"Authorization": "Bearer operator-token-1234"},
        json={},
    )

    assert response.status_code == 200
    assert response.json()["status"] == ApprovalStatus.APPROVED
    assert response.json()["approved_by"] == "operator@example.test"


def test_disabled_simulator_controls() -> None:
    # Default settings disable simulator controls
    settings = Settings(admin_token=None, enable_simulator_controls=False)
    app = create_app(settings=settings)
    client = ApiClient(app)

    reset_res = client.post("/api/simulator/reset")
    assert reset_res.status_code == 403
    assert reset_res.json()["code"] == "controls_disabled"

    fault_res = client.post("/api/simulator/faults/stale_dns_record")
    assert fault_res.status_code == 403
    assert fault_res.json()["code"] == "controls_disabled"


def test_simulator_controls_admin_token_auth() -> None:
    admin_token = "secret-admin-key-12345"
    settings = Settings(admin_token=admin_token, enable_simulator_controls=True)
    app = create_app(settings=settings)
    client = ApiClient(app)

    # Missing token header
    res_missing = client.post("/api/simulator/reset")
    assert res_missing.status_code == 401
    assert res_missing.json()["code"] == "unauthorized"

    # Wrong token header
    res_wrong = client.post(
        "/api/simulator/reset",
        headers={"X-Admin-Token": "wrong-token"},
    )
    assert res_wrong.status_code == 401
    assert res_wrong.json()["code"] == "unauthorized"

    # Correct token header
    res_correct = client.post(
        "/api/simulator/reset",
        headers={"X-Admin-Token": admin_token},
    )
    assert res_correct.status_code == 200
    assert res_correct.json() == {"status": "reset", "active_fault": None}


def test_simulator_all_five_fault_scenarios_and_invalid() -> None:
    admin_token = "secret-admin-key-12345"
    settings = Settings(admin_token=admin_token, enable_simulator_controls=True)
    app = create_app(settings=settings)
    client = ApiClient(app)
    headers = {"X-Admin-Token": admin_token}

    # Verify all 5 fault scenarios
    assert len(FAULT_SCENARIOS) == 5
    for scenario in FAULT_SCENARIOS:
        res = client.post(f"/api/simulator/faults/{scenario}", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "fault_injected"
        assert data["active_fault"] == scenario

    # Invalid fault scenario returns 400 Bad Request with structured error
    res_invalid = client.post("/api/simulator/faults/unknown_fault", headers=headers)
    assert res_invalid.status_code == 400
    body = res_invalid.json()
    assert body["code"] == "invalid_fault"
    assert "unknown_fault" in body["message"]


def test_simulator_assets_and_state_responses() -> None:
    simulator = Simulator()
    app = create_app(simulator=simulator)
    client = ApiClient(app)

    # Assets endpoint
    assets_res = client.get("/api/simulator/assets")
    assert assets_res.status_code == 200
    assets = assets_res.json()
    assert isinstance(assets, list)
    assert len(assets) == len(simulator.assets)
    first = assets[0]
    assert "id" in first
    assert "hostname" in first
    assert "asset_type" in first
    assert "ip_address" in first
    assert "operating_system" in first
    assert "services" in first

    # State endpoint
    state_res = client.get("/api/simulator/state")
    assert state_res.status_code == 200
    state = state_res.json()
    assert state["active_fault"] is None
    assert state["state_revision"] == simulator.state_revision
    assert state["asset_count"] == len(simulator.assets)
    assert state["ticket_count"] == len(simulator.tickets)
    assert state["event_count"] > 0


def test_openapi_paths_and_schemas() -> None:
    app = create_app()
    client = ApiClient(app)

    res = client.get("/api/openapi.json")
    assert res.status_code == 200
    openapi = res.json()

    paths = openapi["paths"]
    expected_paths = [
        "/health/live",
        "/health/ready",
        "/api/tickets",
        "/api/tickets/{ticket_id}",
        "/api/simulator/reset",
        "/api/simulator/faults/{scenario}",
        "/api/simulator/assets",
        "/api/simulator/state",
        "/api/approvals/{approval_id}",
        "/api/approvals/{approval_id}/approve",
        "/api/approvals/{approval_id}/reject",
    ]
    for path in expected_paths:
        assert path in paths, f"Missing path {path} in OpenAPI schema"

    schemas = openapi["components"]["schemas"]
    assert "Ticket" in schemas
    assert "TicketCreate" in schemas
    assert "Asset" in schemas
    assert "SimulatorStateResponse" in schemas


def test_settings_only_use_prefixed_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", "must-be-ignored")
    monkeypatch.setenv("ENABLE_SIMULATOR_CONTROLS", "true")
    monkeypatch.delenv("OPSPILOT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("OPSPILOT_ENABLE_SIMULATOR_CONTROLS", raising=False)
    monkeypatch.delenv("OPSPILOT_DATABASE_URL", raising=False)
    monkeypatch.delenv("OPSPILOT_APPROVER_TOKEN", raising=False)
    monkeypatch.delenv("OPSPILOT_APPROVER_ACTOR_ID", raising=False)
    monkeypatch.delenv("OPSPILOT_APPROVER_LEVEL", raising=False)

    settings = Settings.from_env()

    assert settings.admin_token is None
    assert settings.enable_simulator_controls is False


def test_settings_reject_invalid_boolean_environment_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPSPILOT_ENABLE_SIMULATOR_CONTROLS", "sometimes")

    with pytest.raises(ValueError, match="must be a boolean"):
        Settings.from_env()


def test_settings_reject_weak_admin_token() -> None:
    with pytest.raises(ValidationError):
        Settings(admin_token="too-short", enable_simulator_controls=True)


def test_approver_environment_configuration_is_all_or_nothing_and_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPSPILOT_APPROVER_TOKEN", "trusted-reviewer-token")
    monkeypatch.setenv("OPSPILOT_APPROVER_ACTOR_ID", "admin@example.test")
    monkeypatch.setenv("OPSPILOT_APPROVER_LEVEL", "admin")

    settings = Settings.from_env()
    app = create_app(settings=settings)

    assert "trusted-reviewer-token" not in repr(settings)
    identity = app.state.approver_tokens["trusted-reviewer-token"]
    assert identity.actor_id == "admin@example.test"
    assert identity.approval_level is ApprovalLevel.ADMIN

    with pytest.raises(ValidationError, match="configured together"):
        Settings(approver_token="trusted-reviewer-token")
