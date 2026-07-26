"""Security-boundary tests for authenticated human approval decisions."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI

from backend.api.approval_router import approval_router
from backend.api.approval_schemas import ApproverIdentity
from backend.database import (
    SQLAlchemyApprovalStore,
    SQLAlchemyTicketRepository,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.models import ApprovalLevel, ApprovalStatus, Ticket
from backend.tools import ApprovalGate, build_default_registry
from tests.api_client import ApiClient


def make_app() -> tuple[ApiClient, ApprovalGate]:
    app = FastAPI()
    app.include_router(approval_router)
    gate = ApprovalGate()
    app.state.approval_gate = gate
    app.state.approver_tokens = {
        "operator-token-1234": ApproverIdentity(
            actor_id="operator@example.test",
            approval_level=ApprovalLevel.OPERATOR,
        ),
        "admin-token-123456": ("admin@example.test", ApprovalLevel.ADMIN),
        "requester-token-1234": {
            "actor_id": "remediator-agent",
            "approval_level": "admin",
        },
    }
    return ApiClient(app), gate


def request_approval(
    gate: ApprovalGate,
    *,
    tool_name: str = "restart_service",
    requested_by: str = "remediator-agent",
):
    spec = build_default_registry().get(tool_name)
    payload = spec.input_model.model_validate(
        {"hostname": "sql.internal", "new_ip": "10.0.0.20"}
        if tool_name == "update_dns_record"
        else {"asset_id": uuid4(), "service_name": "sql"}
    )
    return gate.request(
        ticket_id=uuid4(),
        spec=spec,
        payload=payload,
        state_revision=0,
        requested_by=requested_by,
        reason="Evidence supports the bounded remediation",
    )


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_get_requires_valid_token() -> None:
    client, gate = make_app()
    approval = request_approval(gate)

    missing = client.get(f"/api/approvals/{approval.id}")
    wrong = client.get(
        f"/api/approvals/{approval.id}",
        headers=auth("wrong-token"),
    )

    assert missing.status_code == 401
    assert missing.json()["detail"]["code"] == "unauthorized"
    assert missing.headers["www-authenticate"] == "Bearer"
    assert wrong.status_code == 401


def test_get_and_approve_success_use_server_side_identity() -> None:
    client, gate = make_app()
    approval = request_approval(gate)

    fetched = client.get(
        f"/api/approvals/{approval.id}",
        headers=auth("operator-token-1234"),
    )
    approved = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers=auth("operator-token-1234"),
        json={},
    )

    assert fetched.status_code == 200
    assert fetched.json()["id"] == str(approval.id)
    assert approved.status_code == 200
    assert approved.json()["status"] == ApprovalStatus.APPROVED
    assert approved.json()["approved_by"] == "operator@example.test"
    assert approved.json()["approver_level"] == ApprovalLevel.OPERATOR


def test_request_cannot_supply_approver_identity_or_level() -> None:
    client, gate = make_app()
    approval = request_approval(gate)

    response = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers=auth("operator-token-1234"),
        json={"approved_by": "attacker", "approval_level": "admin"},
    )

    assert response.status_code == 422
    assert gate.get(approval.id).status is ApprovalStatus.PENDING


def test_separation_of_duties_is_a_conflict() -> None:
    client, gate = make_app()
    approval = request_approval(gate)

    response = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers=auth("requester-token-1234"),
        json={},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "approval_conflict"
    assert gate.get(approval.id).status is ApprovalStatus.PENDING


def test_insufficient_level_is_a_conflict() -> None:
    client, gate = make_app()
    approval = request_approval(gate, tool_name="update_dns_record")

    response = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers=auth("operator-token-1234"),
        json={},
    )

    assert response.status_code == 409
    assert "below required admin" in response.json()["detail"]["message"]
    assert gate.get(approval.id).status is ApprovalStatus.PENDING


def test_reject_uses_authenticated_actor_and_prevents_second_decision() -> None:
    client, gate = make_app()
    approval = request_approval(gate)

    rejected = client.post(
        f"/api/approvals/{approval.id}/reject",
        headers=auth("operator-token-1234"),
        json={},
    )
    second_decision = client.post(
        f"/api/approvals/{approval.id}/approve",
        headers=auth("admin-token-123456"),
        json={},
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == ApprovalStatus.REJECTED
    assert rejected.json()["approved_by"] == "operator@example.test"
    assert second_decision.status_code == 409


def test_unknown_approval_id_is_stable_404() -> None:
    client, _ = make_app()
    missing_id: UUID = uuid4()

    response = client.post(
        f"/api/approvals/{missing_id}/approve",
        headers=auth("admin-token-123456"),
        json={},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == {
        "code": "approval_not_found",
        "message": f"Approval '{missing_id}' was not found",
    }


def test_database_backed_approval_is_decided_across_request_session(
    tmp_path: Path,
) -> None:
    engine, factory = create_engine_and_session_factory(f"sqlite:///{tmp_path / 'approval-api.db'}")
    create_all(engine)
    ticket = Ticket(
        title="SQL service unavailable",
        description="Evidence confirms the stopped service.",
        requester="ops@example.test",
    )
    try:
        with session_scope(factory) as session:
            SQLAlchemyTicketRepository(session).create(ticket)
            gate = ApprovalGate(store=SQLAlchemyApprovalStore(session))
            spec = build_default_registry().get("restart_service")
            approval = gate.request(
                ticket_id=ticket.id,
                spec=spec,
                payload=spec.input_model.model_validate(
                    {"asset_id": uuid4(), "service_name": "mssqlserver"}
                ),
                state_revision=3,
                requested_by="remediator-agent",
                reason="Restart the exact stopped service",
            )

        app = FastAPI()
        app.include_router(approval_router)
        app.state.approval_gate = None
        app.state.approval_session_factory = factory
        app.state.approver_tokens = {
            "operator-token-1234": ApproverIdentity(
                actor_id="operator@example.test",
                approval_level=ApprovalLevel.OPERATOR,
            )
        }
        response = ApiClient(app).post(
            f"/api/approvals/{approval.id}/approve",
            headers=auth("operator-token-1234"),
            json={},
        )
        assert response.status_code == 200

        with session_scope(factory) as session:
            restored = ApprovalGate(store=SQLAlchemyApprovalStore(session)).get(approval.id)
            assert restored.status is ApprovalStatus.APPROVED
            assert restored.approved_by == "operator@example.test"
    finally:
        engine.dispose()
