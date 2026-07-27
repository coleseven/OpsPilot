"""API integration tests for the deterministic stale-DNS workflow."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest

from backend.api.approval_schemas import ApproverIdentity
from backend.config import Settings
from backend.main import create_app
from backend.models import ApprovalLevel, ApprovalStatus, TicketStatus
from backend.tools import ApprovalGate
from simulator import Simulator
from simulator.core import TICKET_IDS
from tests.api_client import ApiClient

ADMIN_TOKEN = "workflow-admin-token-1234"
STALE_DNS_TICKET_ID = UUID("20000000-0000-4000-8000-000000000001")

FAMILY_API_CASES = (
    (
        "stale_dns_record",
        "update_dns_record",
        {"hostname": "sql.internal", "new_ip": "10.20.0.10"},
    ),
    (
        "sql_service_stopped",
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        },
    ),
    (
        "disk_full",
        "delete_temp_files",
        {
            "asset_id": "10000000-0000-4000-8000-000000000004",
            "max_bytes": 10 * 1024**3,
        },
    ),
    (
        "high_cpu",
        "restart_process",
        {
            "asset_id": "10000000-0000-4000-8000-000000000007",
            "process_name": "intranet-worker",
        },
    ),
    (
        "dns_server_unreachable",
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000006",
            "service_name": "dns",
        },
    ),
)


def make_client() -> tuple[ApiClient, Simulator, ApprovalGate]:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    gate = ApprovalGate()
    app = create_app(
        settings=Settings(),
        simulator=simulator,
        approval_gate=gate,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="admin@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    assert app.state.stale_dns_workflow.gateway.approvals is gate
    assert app.state.approval_gate is gate
    return ApiClient(app), simulator, gate


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def prepare(client: ApiClient) -> dict[str, object]:
    response = client.post(
        f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/prepare",
        json={},
    )
    assert response.status_code == 200
    return response.json()


def test_prepare_get_and_audit_are_deterministic_and_read_only() -> None:
    client, simulator, gate = make_client()

    prepared = prepare(client)
    fetched = client.get(f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}")
    audit = client.get(f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/audit")

    assert prepared["status"] == TicketStatus.AWAITING_APPROVAL
    assert fetched.status_code == 200
    assert fetched.json() == prepared
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"
    assert prepared["approval_id"] is not None
    assert gate.get(UUID(str(prepared["approval_id"]))).status is ApprovalStatus.PENDING

    assert audit.status_code == 200
    audit_body = audit.json()
    assert len(audit_body["evidence"]) == 3
    assert [item["revision"] for item in audit_body["transitions"]] == [1, 2, 3, 4]
    assert len(audit_body["tool_calls"]) == 3
    assert all(not item["state_changing"] for item in audit_body["tool_calls"])


def test_complete_before_authenticated_approval_fails_closed() -> None:
    client, simulator, gate = make_client()
    prepared = prepare(client)

    response = client.post(
        f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/complete",
        json={},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "workflow_conflict"
    assert response.json()["message"] == "approval has not been granted"
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"
    assert gate.get(UUID(str(prepared["approval_id"]))).status is ApprovalStatus.PENDING


def test_approval_requires_authentication_and_exact_empty_command_contracts() -> None:
    client, simulator, gate = make_client()
    prepared = prepare(client)
    approval_id = prepared["approval_id"]

    unauthorized = client.post(
        f"/api/approvals/{approval_id}/approve",
        json={},
    )
    injected_workflow_fields = client.post(
        f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/complete",
        json={"approval_id": approval_id, "new_ip": "203.0.113.9"},
    )

    assert unauthorized.status_code == 401
    assert injected_workflow_fields.status_code == 422
    assert gate.get(UUID(str(approval_id))).status is ApprovalStatus.PENDING
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_rejected_approval_escalates_without_running_remediation() -> None:
    client, simulator, gate = make_client()
    prepared = prepare(client)
    approval_id = UUID(str(prepared["approval_id"]))
    rejected = client.post(
        f"/api/approvals/{approval_id}/reject",
        headers=auth(),
        json={},
    )

    completed = client.post(
        f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/complete",
        json={},
    )

    assert rejected.status_code == 200
    assert gate.get(approval_id).status is ApprovalStatus.REJECTED
    assert completed.status_code == 200
    assert completed.json()["status"] == TicketStatus.ESCALATED
    assert completed.json()["remediation_tool_call_id"] is None
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_authenticated_approval_completes_and_exposes_fresh_audit() -> None:
    client, simulator, gate = make_client()
    prepared = prepare(client)
    approval_id = UUID(str(prepared["approval_id"]))

    approved = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers=auth(),
        json={},
    )
    completed = client.post(
        f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/complete",
        json={},
    )
    audit = client.get(f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/audit")

    assert approved.status_code == 200
    assert completed.status_code == 200
    assert completed.json()["status"] == TicketStatus.RESOLVED
    assert completed.json()["verification"]["success"] is True
    assert gate.get(approval_id).status is ApprovalStatus.CONSUMED
    assert simulator.dns_records["sql.internal"] == "10.20.0.10"

    transitions = audit.json()["transitions"]
    assert [item["revision"] for item in transitions] == list(range(1, 9))
    tool_calls = audit.json()["tool_calls"]
    assert len(tool_calls) == 5
    mutation = next(item for item in tool_calls if item["state_changing"])
    assert mutation["tool_name"] == "update_dns_record"
    assert mutation["approval_id"] == str(approval_id)
    assert mutation["approved_by"] == "admin@example.test"


def test_missing_workflow_and_ticket_have_stable_not_found_errors() -> None:
    client, _, _ = make_client()
    missing_id = uuid4()

    get_missing = client.get(f"/api/workflows/stale-dns/{missing_id}")
    prepare_missing = client.post(
        f"/api/workflows/stale-dns/{missing_id}/prepare",
        json={},
    )

    assert get_missing.status_code == 404
    assert get_missing.json()["code"] == "workflow_not_found"
    assert prepare_missing.status_code == 404
    assert prepare_missing.json()["code"] == "ticket_not_found"


def test_database_mode_without_shared_durable_gate_fails_closed(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(database_url=f"sqlite:///{tmp_path / 'workflow.db'}"),
    )
    try:
        response = ApiClient(app).post(
            f"/api/workflows/stale-dns/{STALE_DNS_TICKET_ID}/complete",
            json={},
        )
        assert response.status_code == 503
        assert response.json()["code"] == "workflow_unavailable"
    finally:
        app.state.database_engine.dispose()


@pytest.mark.parametrize(("family", "tool_name", "expected_payload"), FAMILY_API_CASES)
def test_ticket_scoped_api_completes_each_exact_family_workflow(
    family: str,
    tool_name: str,
    expected_payload: dict[str, object],
) -> None:
    simulator = Simulator()
    simulator.inject_fault(family)
    revision_after_fault = simulator.state_revision
    gate = ApprovalGate()
    app = create_app(
        settings=Settings(),
        simulator=simulator,
        approval_gate=gate,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="admin@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    client = ApiClient(app)
    ticket_id = TICKET_IDS[family]

    prepared_response = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
    assert prepared_response.status_code == 200
    prepared = prepared_response.json()
    assert prepared["fault_family"] == family
    assert prepared["status"] == TicketStatus.AWAITING_APPROVAL
    assert prepared["approval_request"]["tool_name"] == tool_name
    assert prepared["approval_request"]["payload"] == expected_payload
    assert prepared["approval_request"]["state_revision"] == revision_after_fault
    assert simulator.state_revision == revision_after_fault

    approval_id = UUID(prepared["approval_id"])
    approved = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers=auth(),
        json={},
    )
    completed = client.post(f"/api/workflows/{ticket_id}/complete", json={})
    audit = client.get(f"/api/workflows/{ticket_id}/audit")

    assert approved.status_code == 200
    assert completed.status_code == 200
    completed_body = completed.json()
    assert completed_body["status"] == TicketStatus.RESOLVED
    assert completed_body["verification"]["success"] is True
    assert simulator.state_revision == revision_after_fault + 1
    assert gate.get(approval_id).status is ApprovalStatus.CONSUMED

    audit_body = audit.json()
    mutations = [record for record in audit_body["tool_calls"] if record["state_changing"]]
    assert len(mutations) == 1
    assert mutations[0]["tool_name"] == tool_name
    assert mutations[0]["request_payload"] == expected_payload
    verification_ids = set(completed_body["verification"]["evidence_ids"])
    verification_revisions = {
        record["simulator_revision"]
        for record in audit_body["evidence"]
        if record["id"] in verification_ids
    }
    assert verification_revisions == {simulator.state_revision}


def test_legacy_stale_dns_alias_rejects_another_family_ticket() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    revision_after_fault = simulator.state_revision
    app = create_app(settings=Settings(), simulator=simulator, approval_gate=ApprovalGate())
    ticket_id = TICKET_IDS["sql_service_stopped"]

    response = ApiClient(app).post(
        f"/api/workflows/stale-dns/{ticket_id}/prepare",
        json={},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "workflow_conflict"
    assert response.json()["message"] == "legacy stale-DNS route only accepts stale-DNS tickets"
    assert simulator.state_revision == revision_after_fault
