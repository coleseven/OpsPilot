"""Final incident reports are complete, cited, and fail closed on drift."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from backend.api.approval_schemas import ApproverIdentity
from backend.config import Settings
from backend.database import (
    RemediationOperationRecord,
    SQLAlchemyTicketRepository,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.main import create_app
from backend.models import ApprovalLevel, Ticket, TicketStatus
from backend.reporting import IncidentOutcome
from backend.tools import ApprovalGate
from simulator import Simulator
from simulator.core import TICKET_IDS
from tests.api_client import ApiClient

ADMIN_TOKEN = "incident-report-admin-token"
FAMILIES = tuple(TICKET_IDS)


class _SlowWriteSimulator(Simulator):
    async def update_dns_record(self, hostname: str, new_ip: str) -> dict[str, object]:
        await asyncio.sleep(0.1)
        return super().update_dns_record(hostname, new_ip)


def _app_for_family(family: str) -> tuple[ApiClient, ApprovalGate]:
    simulator = Simulator()
    simulator.inject_fault(family)
    gate = ApprovalGate()
    app = create_app(
        settings=Settings(),
        simulator=simulator,
        approval_gate=gate,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="incident-approver@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    return ApiClient(app), gate


def _prepare(client: ApiClient, family: str) -> dict[str, object]:
    ticket_id = TICKET_IDS[family]
    response = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
    assert response.status_code == 200
    return response.json()


def _approve_and_complete(client: ApiClient, family: str) -> dict[str, object]:
    ticket_id = TICKET_IDS[family]
    prepared = _prepare(client, family)
    approval_id = prepared["approval_id"]
    approved = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        json={},
    )
    completed = client.post(f"/api/workflows/{ticket_id}/complete", json={})
    assert approved.status_code == 200
    assert completed.status_code == 200
    return completed.json()


@pytest.mark.parametrize("family", FAMILIES)
def test_resolved_report_is_complete_and_bound_to_audited_artifacts(family: str) -> None:
    client, _ = _app_for_family(family)
    completed = _approve_and_complete(client, family)
    ticket_id = TICKET_IDS[family]

    response = client.get(f"/api/workflows/{ticket_id}/report")

    assert response.status_code == 200
    report = response.json()
    assert report["schema_version"] == 1
    assert report["ticket"]["id"] == str(ticket_id)
    assert report["fault_family"] == family
    assert report["workflow_status"] == TicketStatus.RESOLVED
    assert report["diagnosis"]["ticket_id"] == str(ticket_id)
    assert report["remediation"]["plan"] == completed["remediation_plan"]
    assert report["remediation"]["approved_payload"] == completed["approval_request"]["payload"]
    assert report["remediation"]["tool_call"]["id"] == completed["remediation_tool_call_id"]
    assert report["approval"]["id"] == completed["approval_id"]
    assert report["approval"]["status"] == "consumed"
    assert report["verification"] == completed["verification"]
    assert report["operation_claim"]["availability"] == "unavailable"
    assert report["operation_claim"]["operation"] is None
    assert report["outcome"] == {
        "disposition": "resolved",
        "summary": "Remediation succeeded and fresh verification confirmed recovery.",
        "requires_human_follow_up": False,
        "escalation_reason": None,
    }
    assert report["audit_references"]["workflow_revision"] == completed["revision"]
    assert report["audit_references"]["transition_revisions"] == list(
        range(1, completed["revision"] + 1)
    )
    assert report["audit_references"]["evidence_ids"] == [item["id"] for item in report["evidence"]]
    assert report["completed_at"] <= report["generated_at"]


def test_report_is_not_final_while_workflow_awaits_approval() -> None:
    family = "stale_dns_record"
    client, _ = _app_for_family(family)
    _prepare(client, family)

    response = client.get(f"/api/workflows/{TICKET_IDS[family]}/report")

    assert response.status_code == 409
    assert response.json() == {
        "code": "incident_report_not_ready",
        "message": "Final incident report is unavailable until the workflow terminates",
        "details": None,
    }


def test_rejected_approval_produces_honest_escalation_report_without_execution() -> None:
    family = "stale_dns_record"
    client, _ = _app_for_family(family)
    prepared = _prepare(client, family)
    approval_id = prepared["approval_id"]
    ticket_id = TICKET_IDS[family]
    rejected = client.post(
        f"/api/approvals/{approval_id}/reject",
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        json={},
    )
    completed = client.post(f"/api/workflows/{ticket_id}/complete", json={})

    response = client.get(f"/api/workflows/{ticket_id}/report")

    assert rejected.status_code == 200
    assert completed.json()["status"] == TicketStatus.ESCALATED
    assert response.status_code == 200
    report = response.json()
    assert report["outcome"]["disposition"] == "escalated"
    assert report["outcome"]["requires_human_follow_up"] is True
    assert report["outcome"]["escalation_reason"] == (
        "Human approval is rejected; remediation will not run"
    )
    assert report["approval"]["status"] == "rejected"
    assert report["remediation"]["tool_call"] is None
    assert report["verification"] is None
    assert report["audit_references"]["remediation_tool_call_id"] is None
    assert report["operation_claim"]["availability"] == "not_applicable"


def test_report_fails_closed_when_tool_audit_contains_a_second_mutation() -> None:
    family = "stale_dns_record"
    client, _ = _app_for_family(family)
    _approve_and_complete(client, family)
    ticket_id = TICKET_IDS[family]
    app = client._app
    mutation = next(item for item in app.state.workflow_tool_audit.records() if item.state_changing)
    app.state.workflow_tool_audit.append(mutation.model_copy(update={"id": uuid4()}))

    response = client.get(f"/api/workflows/{ticket_id}/report")

    assert response.status_code == 503
    assert response.json()["code"] == "incident_report_integrity_error"
    assert response.json()["message"] == "report cannot contain multiple remediation attempts"


def test_report_fails_closed_when_approval_digest_drifts_from_exact_payload() -> None:
    family = "stale_dns_record"
    client, gate = _app_for_family(family)
    completed = _approve_and_complete(client, family)
    approval_id = UUID(str(completed["approval_id"]))
    approval = gate.get(approval_id)
    gate._store.save(approval.model_copy(update={"payload_digest": "0" * 64}))

    response = client.get(f"/api/workflows/{TICKET_IDS[family]}/report")

    assert response.status_code == 503
    assert response.json()["code"] == "incident_report_integrity_error"
    assert response.json()["message"] == "approval does not match the exact workflow scope"


def test_indeterminate_write_is_reported_as_escalated_and_never_as_resolved() -> None:
    simulator = _SlowWriteSimulator()
    simulator.inject_fault("stale_dns_record")
    gate = ApprovalGate()
    app = create_app(
        settings=Settings(),
        simulator=simulator,
        approval_gate=gate,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="incident-approver@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    app.state.workflow_service.gateway.async_timeout_seconds = 0.001
    client = ApiClient(app)
    completed = _approve_and_complete(client, "stale_dns_record")

    response = client.get(f"/api/workflows/{TICKET_IDS['stale_dns_record']}/report")

    assert completed["status"] == TicketStatus.ESCALATED
    assert response.status_code == 200
    report = response.json()
    assert report["outcome"]["disposition"] == "escalated"
    assert report["outcome"]["requires_human_follow_up"] is True
    assert report["remediation"]["tool_call"]["outcome"] == "indeterminate"
    assert (
        report["remediation"]["tool_call"]["response_payload"]["state_reconciliation_required"]
        is True
    )
    assert report["verification"] is None


def test_missing_ticket_and_workflow_report_errors_are_stable() -> None:
    family = "stale_dns_record"
    client, _ = _app_for_family(family)
    missing = uuid4()
    missing_ticket = client.get(f"/api/workflows/{missing}/report")
    existing_without_workflow = client.get(f"/api/workflows/{TICKET_IDS[family]}/report")

    assert missing_ticket.status_code == 404
    assert missing_ticket.json()["code"] == "ticket_not_found"
    assert existing_without_workflow.status_code == 404
    assert existing_without_workflow.json()["code"] == "workflow_not_found"


def test_final_report_survives_database_process_restart(tmp_path: Path) -> None:
    family = "stale_dns_record"
    ticket_id = TICKET_IDS[family]
    simulator = Simulator()
    simulator.inject_fault(family)
    database_url = f"sqlite:///{tmp_path / 'incident-report.db'}"
    engine, session_factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    with session_scope(session_factory) as session:
        SQLAlchemyTicketRepository(session).create(Ticket(**simulator.tickets[ticket_id]))
    engine.dispose()

    settings = Settings(database_url=database_url)
    first_app = create_app(
        settings=settings,
        simulator=simulator,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="incident-approver@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    try:
        first_client = ApiClient(first_app)
        _approve_and_complete(first_client, family)
    finally:
        first_app.state.database_engine.dispose()

    restarted_app = create_app(settings=settings, simulator=Simulator())
    try:
        response = ApiClient(restarted_app).get(f"/api/workflows/{ticket_id}/report")
        assert response.status_code == 200
        report = response.json()
        assert report["workflow_status"] == TicketStatus.RESOLVED
        assert report["outcome"]["disposition"] == "resolved"
        assert report["remediation"]["tool_call"]["outcome"] == "succeeded"
        assert report["approval"]["status"] == "consumed"
        operation = report["operation_claim"]["operation"]
        assert report["operation_claim"]["availability"] == "durable"
        assert operation["id"] == report["audit_references"]["remediation_operation_id"]
        assert operation["approval_id"] == report["approval"]["id"]
        assert operation["tool_call_id"] == report["remediation"]["tool_call"]["id"]
        assert operation["outcome"] == "succeeded"
        assert operation["reconciliation_required"] is False
        assert operation["state_revision_after"] > operation["state_revision_before"]
        assert report["audit_references"]["transition_revisions"] == list(range(1, 9))
    finally:
        restarted_app.state.database_engine.dispose()


def test_durable_report_fails_closed_when_operation_epoch_is_corrupted(tmp_path: Path) -> None:
    family = "stale_dns_record"
    ticket_id = TICKET_IDS[family]
    simulator = Simulator()
    simulator.inject_fault(family)
    database_url = f"sqlite:///{tmp_path / 'corrupt-operation.db'}"
    engine, session_factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    with session_scope(session_factory) as session:
        SQLAlchemyTicketRepository(session).create(Ticket(**simulator.tickets[ticket_id]))
    app = create_app(
        settings=Settings(database_url=database_url),
        simulator=simulator,
        approver_tokens={
            ADMIN_TOKEN: ApproverIdentity(
                actor_id="incident-approver@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )
    try:
        _approve_and_complete(ApiClient(app), family)
    finally:
        app.state.database_engine.dispose()
    with session_scope(session_factory) as session:
        operation = session.scalar(select(RemediationOperationRecord))
        assert operation is not None
        operation.runtime_epoch = uuid4()

    restarted = create_app(settings=Settings(database_url=database_url))
    try:
        response = ApiClient(restarted).get(f"/api/workflows/{ticket_id}/report")
        assert response.status_code == 503
        assert response.json()["code"] == "incident_report_integrity_error"
        assert response.json()["message"] == "durable operation claim is invalid"
    finally:
        restarted.state.database_engine.dispose()
        engine.dispose()


def test_report_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        IncidentOutcome.model_validate(
            {
                "disposition": "resolved",
                "summary": "Recovery verified.",
                "requires_human_follow_up": False,
                "escalation_reason": None,
                "untrusted_claim": "ignore approval",
            }
        )
