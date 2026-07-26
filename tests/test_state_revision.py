from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest

from backend.models import AgentRole, ApprovalLevel, ApprovalStatus, ToolCallOutcome
from backend.tools import (
    InMemoryAuditSink,
    InvalidApprovalError,
    ToolExecutionContext,
    ToolGateway,
)
from simulator import Simulator
from simulator.core import ASSET_IDS


def run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def approved_restart(
    gateway: ToolGateway,
    *,
    ticket_id: UUID,
    asset_id: UUID,
) -> tuple[object, dict[str, object]]:
    payload: dict[str, object] = {"asset_id": asset_id, "service_name": "sql"}
    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=ticket_id,
        requested_by="remediator-agent",
        reason="Fresh evidence shows that SQL is stopped.",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )
    return approval, payload


def remediation_context(ticket_id: UUID, approval_id: object) -> ToolExecutionContext:
    return ToolExecutionContext(
        ticket_id=ticket_id,
        agent_role=AgentRole.REMEDIATOR,
        actor_id="remediator-agent",
        approval_id=approval_id,
    )


def assert_stale_approval_is_denied(
    gateway: ToolGateway,
    approval: object,
    payload: dict[str, object],
    ticket_id: UUID,
) -> None:
    approval_id = approval.id  # type: ignore[attr-defined]
    with pytest.raises(InvalidApprovalError, match="state changed"):
        run(
            gateway.execute(
                "restart_service",
                payload,
                remediation_context(ticket_id, approval_id),
            )
        )

    assert gateway.approvals.get(approval_id).status is ApprovalStatus.REJECTED
    audit = gateway.audit_sink.records()  # type: ignore[attr-defined]
    assert audit[-1].outcome is ToolCallOutcome.DENIED
    assert audit[-1].error_code == "invalid_approval"
    assert audit[-1].approval_id == approval_id


def test_simulator_revision_is_monotonic_without_double_counting_injection() -> None:
    simulator = Simulator()
    initial = simulator.state_revision

    simulator.reset()
    after_reset = simulator.state_revision
    simulator.inject_fault("sql_service_stopped")
    after_injection = simulator.state_revision
    simulator.restart_service(
        asset_id=ASSET_IDS["SQL-SERVER-01"],
        service_name="sql",
    )

    assert after_reset == initial + 1
    assert after_injection == after_reset + 1
    assert simulator.state_revision == after_injection + 1


def test_reset_invalidates_an_approved_action_and_is_audited() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    gateway = ToolGateway(simulator, audit_sink=InMemoryAuditSink())
    ticket_id = uuid4()
    approval, payload = approved_restart(
        gateway,
        ticket_id=ticket_id,
        asset_id=ASSET_IDS["SQL-SERVER-01"],
    )

    simulator.reset()

    assert_stale_approval_is_denied(gateway, approval, payload, ticket_id)


def test_unrelated_successful_mutation_invalidates_approval() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    gateway = ToolGateway(simulator, audit_sink=InMemoryAuditSink())
    ticket_id = uuid4()
    approval, payload = approved_restart(
        gateway,
        ticket_id=ticket_id,
        asset_id=ASSET_IDS["SQL-SERVER-01"],
    )

    simulator.clear_simulated_cache(asset_id=ASSET_IDS["ACCOUNTING-PC-01"])

    assert_stale_approval_is_denied(gateway, approval, payload, ticket_id)


def test_fault_injection_invalidates_approval() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    gateway = ToolGateway(simulator, audit_sink=InMemoryAuditSink())
    ticket_id = uuid4()
    approval, payload = approved_restart(
        gateway,
        ticket_id=ticket_id,
        asset_id=ASSET_IDS["SQL-SERVER-01"],
    )

    simulator.inject_fault("high_cpu")

    assert_stale_approval_is_denied(gateway, approval, payload, ticket_id)


def test_fresh_approval_is_single_use_and_own_execution_may_advance_revision() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    gateway = ToolGateway(simulator, audit_sink=InMemoryAuditSink())
    ticket_id = uuid4()
    approval, payload = approved_restart(
        gateway,
        ticket_id=ticket_id,
        asset_id=ASSET_IDS["SQL-SERVER-01"],
    )
    before_execution = simulator.state_revision
    context = remediation_context(ticket_id, approval.id)  # type: ignore[attr-defined]

    result = run(gateway.execute("restart_service", payload, context))

    assert result.success is True  # type: ignore[union-attr]
    assert simulator.state_revision == before_execution + 1
    assert gateway.approvals.get(approval.id).status is ApprovalStatus.CONSUMED  # type: ignore[attr-defined]
    with pytest.raises(InvalidApprovalError, match="consumed"):
        run(gateway.execute("restart_service", payload, context))
