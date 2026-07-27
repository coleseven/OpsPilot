from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.models import (
    ApprovalLevel,
    ApprovalStatus,
    FaultFamily,
    RiskLevel,
    Ticket,
    TicketStatus,
)
from backend.retrieval import LocalRunbookIndex, LocalRunbookToolSearch
from backend.tools import InMemoryAuditSink, ToolGateway, payload_digest
from backend.workflow import (
    DeterministicWorkflowService,
    WorkflowNotReadyError,
    WorkflowRunNotFoundError,
)
from simulator import Simulator
from simulator.core import ASSET_IDS, TICKET_IDS


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def fixed_clock() -> datetime:
    return datetime(2026, 7, 27, 18, 0, tzinfo=UTC)


def simulator_with_runbooks() -> Simulator:
    root = Path(__file__).parents[1] / "knowledge" / "runbooks"
    return Simulator(runbook_search=LocalRunbookToolSearch(LocalRunbookIndex.from_directory(root)))


FAMILY_CASES = (
    (
        FaultFamily.SQL_SERVICE_STOPPED,
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        },
        6,
        8,
    ),
    (
        FaultFamily.DISK_FULL,
        "delete_temp_files",
        {
            "asset_id": "10000000-0000-4000-8000-000000000004",
            "max_bytes": 10 * 1024**3,
        },
        4,
        5,
    ),
    (
        FaultFamily.HIGH_CPU,
        "restart_process",
        {
            "asset_id": "10000000-0000-4000-8000-000000000007",
            "process_name": "intranet-worker",
        },
        4,
        5,
    ),
    (
        FaultFamily.DNS_SERVER_UNREACHABLE,
        "restart_service",
        {
            "asset_id": "10000000-0000-4000-8000-000000000006",
            "service_name": "dns",
        },
        6,
        9,
    ),
)


@pytest.mark.parametrize(
    ("family", "tool_name", "expected_payload", "prepare_calls", "total_calls"),
    FAMILY_CASES,
)
def test_remaining_fault_families_pause_for_exact_approval_and_resolve(
    family: FaultFamily,
    tool_name: str,
    expected_payload: dict[str, object],
    prepare_calls: int,
    total_calls: int,
) -> None:
    simulator = simulator_with_runbooks()
    simulator.inject_fault(family.value)
    gateway = ToolGateway(simulator)
    service = DeterministicWorkflowService(gateway, clock=fixed_clock)
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])

    prepared = run(service.prepare(ticket, family))

    assert prepared.status is TicketStatus.AWAITING_APPROVAL
    assert prepared.fault_family is family
    assert prepared.diagnostic_tool_calls_used == prepare_calls
    assert prepared.approval_id is not None
    assert prepared.approval_request is not None
    assert prepared.approval_request.tool_name == tool_name
    assert prepared.approval_request.payload == expected_payload
    assert prepared.approval_request.payload_digest == payload_digest(expected_payload)
    assert prepared.approval_request.state_revision == simulator.state_revision
    assert prepared.approval_request.risk_level is RiskLevel.MEDIUM
    assert prepared.approval_request.required_level is ApprovalLevel.OPERATOR
    assert prepared.remediation_plan is not None
    assert prepared.remediation_plan.tool_name == tool_name

    approved = gateway.approvals.approve(
        prepared.approval_id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )
    assert approved.status is ApprovalStatus.APPROVED

    completed = run(service.complete(ticket.id, family))

    assert completed.status is TicketStatus.RESOLVED
    assert completed.verification is not None
    assert completed.verification.success is True
    assert completed.remediation_tool_call_id is not None
    assert completed.diagnostic_tool_calls_used == total_calls
    assert gateway.approvals.get(prepared.approval_id).status is ApprovalStatus.CONSUMED


@pytest.mark.parametrize(("family", "_tool", "_payload", "_prepare", "_total"), FAMILY_CASES)
def test_healthy_state_escalates_without_approval_or_mutation(
    family: FaultFamily,
    _tool: str,
    _payload: dict[str, object],
    _prepare: int,
    _total: int,
) -> None:
    simulator = simulator_with_runbooks()
    before_revision = simulator.state_revision
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    service = DeterministicWorkflowService(ToolGateway(simulator), clock=fixed_clock)

    result = run(service.prepare(ticket, family))

    assert result.status is TicketStatus.ESCALATED
    assert result.approval_id is None
    assert result.remediation_tool_call_id is None
    assert result.escalation_reason is not None
    assert simulator.state_revision == before_revision


def test_stopped_sql_rejects_dns_and_inventory_agreement_on_unapproved_ip() -> None:
    simulator = simulator_with_runbooks()
    family = FaultFamily.SQL_SERVICE_STOPPED
    simulator.inject_fault(family.value)
    simulator.assets[ASSET_IDS["SQL-SERVER-01"]].ip_address = "10.20.0.99"
    simulator.dns_records["sql.internal"] = "10.20.0.99"
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    service = DeterministicWorkflowService(ToolGateway(simulator), clock=fixed_clock)

    result = run(service.prepare(ticket, family))

    assert result.status is TicketStatus.ESCALATED
    assert result.approval_id is None


@pytest.mark.parametrize(
    ("family", "hostname", "event_type", "metadata_key", "bad_value"),
    (
        (
            FaultFamily.DISK_FULL,
            "FILE-SERVER-01",
            "disk_exhaustion",
            "utilization_percent",
            50.0,
        ),
        (
            FaultFamily.HIGH_CPU,
            "INTRANET-WEB-01",
            "high_cpu",
            "cpu_percent",
            50.0,
        ),
        (
            FaultFamily.DNS_SERVER_UNREACHABLE,
            "DNS-SERVER-01",
            "dns_service_unreachable",
            "port",
            5353,
        ),
    ),
)
def test_contradictory_event_metadata_escalates_without_approval(
    family: FaultFamily,
    hostname: str,
    event_type: str,
    metadata_key: str,
    bad_value: object,
) -> None:
    simulator = simulator_with_runbooks()
    simulator.inject_fault(family.value)
    for event in simulator.events[ASSET_IDS[hostname]]:
        if event["event_type"] == event_type:
            event["metadata"][metadata_key] = bad_value
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    service = DeterministicWorkflowService(ToolGateway(simulator), clock=fixed_clock)

    result = run(service.prepare(ticket, family))

    assert result.status is TicketStatus.ESCALATED
    assert result.approval_id is None


def test_one_run_store_freezes_family_for_ticket() -> None:
    simulator = simulator_with_runbooks()
    simulator.inject_fault(FaultFamily.SQL_SERVICE_STOPPED.value)
    ticket = Ticket.model_validate(
        simulator.tickets[TICKET_IDS[FaultFamily.SQL_SERVICE_STOPPED.value]]
    )
    service = DeterministicWorkflowService(ToolGateway(simulator), clock=fixed_clock)

    run(service.prepare(ticket, FaultFamily.SQL_SERVICE_STOPPED))

    with pytest.raises(WorkflowNotReadyError, match="already exists"):
        run(service.prepare(ticket, FaultFamily.SQL_SERVICE_STOPPED))
    with pytest.raises(WorkflowRunNotFoundError, match="is not high_cpu"):
        service.get(ticket.id, FaultFamily.HIGH_CPU)


class RevisionChangingSqlSimulator(Simulator):
    """Simulate external state movement between SQL verification observations."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._port_checks = 0

    def check_port(self, *, asset_id: Any, port: int) -> dict[str, Any]:
        self._port_checks += 1
        result = super().check_port(asset_id=asset_id, port=port)
        if self._port_checks == 2:
            self.state_revision += 1
        return result


class WrongAddressAfterDnsRestartSimulator(Simulator):
    """Keep the service healthy while returning an incorrect post-write address."""

    def restart_service(self, *, asset_id: Any, service_name: str) -> dict[str, Any]:
        result = super().restart_service(asset_id=asset_id, service_name=service_name)
        if service_name == "dns" and result["success"] is True:
            self.dns_records["sql.internal"] = "10.20.0.99"
        return result


def test_unreachable_dns_verification_requires_authoritative_sql_address() -> None:
    root = Path(__file__).parents[1] / "knowledge" / "runbooks"
    simulator = WrongAddressAfterDnsRestartSimulator(
        runbook_search=LocalRunbookToolSearch(LocalRunbookIndex.from_directory(root))
    )
    family = FaultFamily.DNS_SERVER_UNREACHABLE
    simulator.inject_fault(family.value)
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    gateway = ToolGateway(simulator)
    service = DeterministicWorkflowService(gateway, clock=fixed_clock)
    prepared = run(service.prepare(ticket, family))
    assert prepared.approval_id is not None
    gateway.approvals.approve(
        prepared.approval_id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )

    completed = run(service.complete(ticket.id, family))

    assert completed.status is TicketStatus.ESCALATED
    assert completed.verification is not None
    assert completed.verification.success is False


def test_mixed_revision_verification_escalates_after_one_write() -> None:
    root = Path(__file__).parents[1] / "knowledge" / "runbooks"
    simulator = RevisionChangingSqlSimulator(
        runbook_search=LocalRunbookToolSearch(LocalRunbookIndex.from_directory(root))
    )
    family = FaultFamily.SQL_SERVICE_STOPPED
    simulator.inject_fault(family.value)
    ticket = Ticket.model_validate(simulator.tickets[TICKET_IDS[family.value]])
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, audit_sink=audit)
    service = DeterministicWorkflowService(gateway, clock=fixed_clock)
    prepared = run(service.prepare(ticket, family))
    assert prepared.approval_id is not None
    gateway.approvals.approve(
        prepared.approval_id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )

    completed = run(service.complete(ticket.id, family))

    assert completed.status is TicketStatus.ESCALATED
    assert completed.verification is not None
    assert completed.verification.success is False
    writes = [record for record in audit.records() if record.state_changing]
    assert len(writes) == 1
