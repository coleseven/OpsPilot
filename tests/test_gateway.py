import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalStatus,
    ServiceState,
    ToolCallOutcome,
)
from backend.tools import (
    ApprovalRequiredError,
    InMemoryAuditSink,
    InvalidApprovalError,
    ToolAuthorizationError,
    ToolExecutionContext,
    ToolGateway,
    ToolOutputValidationError,
)


class StubBackend:
    def __init__(self) -> None:
        self.restart_calls = 0

    def resolve_hostname(self, *, hostname: str) -> dict[str, object]:
        return {
            "hostname": hostname,
            "resolved": True,
            "ip_address": "10.0.0.10",
            "resolver": "DNS-SERVER-01",
        }

    def restart_service(self, *, asset_id: object, service_name: str) -> dict[str, object]:
        self.restart_calls += 1
        return {
            "success": True,
            "previous_state": ServiceState.STOPPED,
            "new_state": ServiceState.RUNNING,
        }


def run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def context(
    role: AgentRole,
    *,
    ticket_id: object | None = None,
    approval_id: object | None = None,
) -> ToolExecutionContext:
    return ToolExecutionContext(
        ticket_id=ticket_id or uuid4(),
        agent_role=role,
        actor_id=f"{role.value}-agent",
        approval_id=approval_id,
    )


def test_read_only_call_is_role_limited_and_audited() -> None:
    audit = InMemoryAuditSink()
    gateway = ToolGateway(StubBackend(), audit_sink=audit)

    result = run(
        gateway.execute(
            "resolve_hostname",
            {"hostname": "sql.internal"},
            context(AgentRole.INVESTIGATOR),
        )
    )

    assert result.resolved is True  # type: ignore[union-attr]
    assert audit.records()[0].outcome is ToolCallOutcome.SUCCEEDED

    with pytest.raises(ToolAuthorizationError):
        run(
            gateway.execute(
                "resolve_hostname",
                {"hostname": "sql.internal"},
                context(AgentRole.TRIAGE),
            )
        )

    denied = audit.records()[-1]
    assert denied.outcome is ToolCallOutcome.DENIED
    assert denied.error_code == "tool_not_allowed"


def test_state_change_fails_closed_without_approval() -> None:
    backend = StubBackend()
    audit = InMemoryAuditSink()
    gateway = ToolGateway(backend, audit_sink=audit)

    with pytest.raises(ApprovalRequiredError):
        run(
            gateway.execute(
                "restart_service",
                {"asset_id": str(uuid4()), "service_name": "sql"},
                context(AgentRole.REMEDIATOR),
            )
        )

    assert backend.restart_calls == 0
    assert audit.records()[-1].outcome is ToolCallOutcome.DENIED
    assert audit.records()[-1].error_code == "approval_required"


def test_approval_is_exact_action_single_use_and_separation_of_duties() -> None:
    backend = StubBackend()
    audit = InMemoryAuditSink()
    gateway = ToolGateway(backend, audit_sink=audit)
    ticket_id = uuid4()
    asset_id = uuid4()
    payload = {"asset_id": asset_id, "service_name": "sql"}

    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=ticket_id,
        requested_by="remediator-agent",
        reason="SQL is stopped and port 1433 is closed",
    )

    with pytest.raises(InvalidApprovalError, match="own action"):
        gateway.approvals.approve(
            approval.id,
            approved_by="remediator-agent",
            approver_level=ApprovalLevel.OPERATOR,
        )

    approved = gateway.approvals.approve(
        approval.id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )
    assert approved.status is ApprovalStatus.APPROVED

    execution_context = context(
        AgentRole.REMEDIATOR,
        ticket_id=ticket_id,
        approval_id=approval.id,
    )
    result = run(gateway.execute("restart_service", payload, execution_context))
    assert result.success is True  # type: ignore[union-attr]
    assert backend.restart_calls == 1
    assert gateway.approvals.get(approval.id).status is ApprovalStatus.CONSUMED

    with pytest.raises(InvalidApprovalError, match="consumed"):
        run(gateway.execute("restart_service", payload, execution_context))
    assert backend.restart_calls == 1
    assert audit.records()[-1].outcome is ToolCallOutcome.DENIED


def test_approval_rejects_changed_payload_and_ticket() -> None:
    gateway = ToolGateway(StubBackend())
    ticket_id = uuid4()
    asset_id = uuid4()
    payload = {"asset_id": asset_id, "service_name": "sql"}

    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=ticket_id,
        requested_by="remediator-agent",
        reason="Evidence supports a restart",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )

    with pytest.raises(InvalidApprovalError, match="payload"):
        run(
            gateway.execute(
                "restart_service",
                {"asset_id": asset_id, "service_name": "different"},
                context(
                    AgentRole.REMEDIATOR,
                    ticket_id=ticket_id,
                    approval_id=approval.id,
                ),
            )
        )

    with pytest.raises(InvalidApprovalError, match="another ticket"):
        run(
            gateway.execute(
                "restart_service",
                payload,
                context(
                    AgentRole.REMEDIATOR,
                    ticket_id=uuid4(),
                    approval_id=approval.id,
                ),
            )
        )


def test_invalid_backend_output_is_audited() -> None:
    class InvalidBackend(StubBackend):
        def resolve_hostname(self, *, hostname: str) -> dict[str, object]:
            return {"hostname": hostname, "resolved": "not-a-boolean"}

    audit = InMemoryAuditSink()
    gateway = ToolGateway(InvalidBackend(), audit_sink=audit)

    with pytest.raises(ToolOutputValidationError):
        run(
            gateway.execute(
                "resolve_hostname",
                {"hostname": "sql.internal"},
                context(AgentRole.INVESTIGATOR),
            )
        )

    record = audit.records()[-1]
    assert record.outcome is ToolCallOutcome.INVALID
    assert record.error_code == "invalid_tool_output"


def test_read_only_tool_rejects_spurious_approval_id() -> None:
    gateway = ToolGateway(StubBackend())

    with pytest.raises(ToolAuthorizationError, match="not accepted"):
        run(
            gateway.execute(
                "resolve_hostname",
                {"hostname": "sql.internal"},
                context(AgentRole.INVESTIGATOR, approval_id=uuid4()),
            )
        )


def test_approval_gate_expires_records() -> None:
    gateway = ToolGateway(StubBackend())
    payload = {"asset_id": uuid4(), "service_name": "sql"}
    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=uuid4(),
        requested_by="remediator-agent",
        reason="SQL is stopped",
    )

    with pytest.raises(InvalidApprovalError, match="expired"):
        gateway.approvals.approve(
            approval.id,
            approved_by="operator@example.test",
            approver_level=ApprovalLevel.OPERATOR,
            now=approval.expires_at.replace(tzinfo=UTC)
            if approval.expires_at.tzinfo is None
            else approval.expires_at,
        )

    assert gateway.approvals.get(approval.id).status is ApprovalStatus.EXPIRED
    assert approval.requested_at <= datetime.now(UTC)
