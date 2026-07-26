import asyncio
import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.database import (
    SQLAlchemyTicketRepository,
    SQLAlchemyWorkflowStateRepository,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.models import (
    ApprovalLevel,
    ApprovalStatus,
    Ticket,
    TicketStatus,
    WorkflowRunLimits,
)
from backend.retrieval import LocalRunbookIndex, LocalRunbookToolSearch
from backend.tools import ToolGateway
from backend.workflow import StaleDnsWorkflow, WorkflowNotReadyError
from simulator import Simulator


def run(coroutine):
    return asyncio.run(coroutine)


def stale_dns_ticket(simulator: Simulator) -> Ticket:
    raw = next(
        ticket
        for ticket in simulator.tickets.values()
        if ticket["category"] == "dns_failure" and "ACCOUNTING-PC-03" in ticket["description"]
    )
    return Ticket.model_validate(raw)


def fixed_clock() -> datetime:
    return datetime(2026, 7, 26, 18, 0, tzinfo=UTC)


def test_complete_stale_dns_workflow_pauses_for_human_and_verifies() -> None:
    runbook_root = Path(__file__).parents[1] / "knowledge" / "runbooks"
    simulator = Simulator(
        runbook_search=LocalRunbookToolSearch(LocalRunbookIndex.from_directory(runbook_root))
    )
    simulator.inject_fault("stale_dns_record")
    gateway = ToolGateway(simulator)
    workflow = StaleDnsWorkflow(gateway, clock=fixed_clock)
    ticket = stale_dns_ticket(simulator)

    prepared = run(workflow.prepare(ticket))

    assert prepared.status is TicketStatus.AWAITING_APPROVAL
    assert prepared.approval_id is not None
    assert prepared.diagnosis is not None
    assert prepared.remediation_plan is not None
    assert prepared.diagnostic_tool_calls_used == 3
    assert prepared.evidence[-1].source_tool == "search_runbooks"
    assert prepared.evidence[-1].data["matches"][0]["runbook_id"] == "RB-DNS-001"
    assert prepared.evidence[-1].data["matches"][0]["untrusted_content"] is True
    assert str(prepared.evidence[-1].data["matches"][0]["citation"]).startswith("runbook://")
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"
    with pytest.raises(WorkflowNotReadyError):
        run(workflow.complete(ticket.id))

    approved = gateway.approvals.approve(
        prepared.approval_id,
        approved_by="admin@example.test",
        approver_level=ApprovalLevel.ADMIN,
    )
    assert approved.status is ApprovalStatus.APPROVED

    completed = run(workflow.complete(ticket.id))

    assert completed.status is TicketStatus.RESOLVED
    assert completed.verification is not None
    assert completed.verification.success is True
    assert completed.remediation_tool_call_id is not None
    assert completed.diagnostic_tool_calls_used == 4
    assert completed.evidence[-1].collected_by.value == "verifier"
    assert completed.evidence[-1].simulator_revision == simulator.state_revision
    assert simulator.dns_records["sql.internal"] == "10.20.0.10"


def test_tool_call_budget_escalates_before_approval_or_mutation() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    gateway = ToolGateway(simulator)
    workflow = StaleDnsWorkflow(
        gateway,
        clock=fixed_clock,
        limits=WorkflowRunLimits(max_diagnostic_tool_calls=1),
    )
    ticket = stale_dns_ticket(simulator)

    result = run(workflow.prepare(ticket))

    assert result.status is TicketStatus.ESCALATED
    assert result.approval_id is None
    assert result.escalation_reason == "Diagnostic tool-call limit exhausted"
    assert result.diagnostic_tool_calls_used == 1
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_irrelevant_retrieval_escalates_before_approval() -> None:
    excerpt = "Investigate sustained CPU utilization."

    def irrelevant_search(*, query: str, limit: int) -> dict[str, object]:
        del query, limit
        return {
            "matches": [
                {
                    "runbook_id": "RB-CPU-001",
                    "title": "Recover from high CPU",
                    "excerpt": excerpt,
                    "score": 0.9,
                    "citation": "runbook://RB-CPU-001/test#L1-L1",
                    "content_digest": hashlib.sha256(excerpt.encode()).hexdigest(),
                    "untrusted_content": True,
                }
            ],
            "error": None,
        }

    simulator = Simulator(runbook_search=irrelevant_search)
    simulator.inject_fault("stale_dns_record")
    workflow = StaleDnsWorkflow(ToolGateway(simulator), clock=fixed_clock)

    result = run(workflow.prepare(stale_dns_ticket(simulator)))

    assert result.status is TicketStatus.ESCALATED
    assert result.escalation_reason == "Relevant stale-DNS runbook evidence is unavailable"
    assert result.approval_id is None
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_rejected_action_escalates_without_mutation() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    gateway = ToolGateway(simulator)
    workflow = StaleDnsWorkflow(gateway, clock=fixed_clock)
    ticket = stale_dns_ticket(simulator)
    prepared = run(workflow.prepare(ticket))
    assert prepared.approval_id is not None
    gateway.approvals.reject(
        prepared.approval_id,
        rejected_by="admin@example.test",
    )

    result = run(workflow.complete(ticket.id))

    assert result.status is TicketStatus.ESCALATED
    assert result.remediation_tool_call_id is None
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_state_change_after_approval_invalidates_action_and_escalates() -> None:
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    gateway = ToolGateway(simulator)
    workflow = StaleDnsWorkflow(gateway, clock=fixed_clock)
    ticket = stale_dns_ticket(simulator)
    prepared = run(workflow.prepare(ticket))
    assert prepared.approval_id is not None
    gateway.approvals.approve(
        prepared.approval_id,
        approved_by="admin@example.test",
        approver_level=ApprovalLevel.ADMIN,
    )
    simulator.inject_fault("stale_dns_record")

    result = run(workflow.complete(ticket.id))

    assert result.status is TicketStatus.ESCALATED
    assert result.remediation_tool_call_id is None
    assert gateway.approvals.get(prepared.approval_id).status is ApprovalStatus.REJECTED
    assert simulator.dns_records["sql.internal"] == "10.20.0.110"


def test_complete_scenario_persists_every_workflow_revision(tmp_path: Path) -> None:
    engine, factory = create_engine_and_session_factory(
        f"sqlite:///{tmp_path / 'workflow-integration.db'}"
    )
    create_all(engine)
    simulator = Simulator()
    simulator.inject_fault("stale_dns_record")
    ticket = stale_dns_ticket(simulator)

    try:
        with session_scope(factory) as session:
            SQLAlchemyTicketRepository(session).create(ticket)
            history = SQLAlchemyWorkflowStateRepository(session)
            history.initialize(
                ticket_id=ticket.id,
                status=TicketStatus.NEW,
                created_at=fixed_clock(),
            )
            gateway = ToolGateway(simulator)
            workflow = StaleDnsWorkflow(
                gateway,
                clock=fixed_clock,
                transition_observer=history.append_event,
            )
            prepared = run(workflow.prepare(ticket))
            assert prepared.approval_id is not None
            gateway.approvals.approve(
                prepared.approval_id,
                approved_by="admin@example.test",
                approver_level=ApprovalLevel.ADMIN,
            )
            completed = run(workflow.complete(ticket.id))
            assert completed.status is TicketStatus.RESOLVED

        with session_scope(factory) as session:
            snapshots = SQLAlchemyWorkflowStateRepository(session).history(ticket.id)
            assert [item.revision for item in snapshots] == list(range(9))
            assert [item.state for item in snapshots] == [
                "new",
                "triaged",
                "investigating",
                "diagnosed",
                "awaiting_approval",
                "approved",
                "remediating",
                "verifying",
                "resolved",
            ]
    finally:
        engine.dispose()
