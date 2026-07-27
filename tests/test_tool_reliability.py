import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalStatus,
    ServiceState,
    Ticket,
    TicketStatus,
    ToolCallOutcome,
    WorkflowRunLimits,
)
from backend.retrieval import LocalRunbookIndex, LocalRunbookToolSearch
from backend.tools import (
    InMemoryAuditSink,
    ToolExecutionContext,
    ToolGateway,
    ToolInputValidationError,
    ToolTimeoutError,
)
from backend.workflow import StaleDnsWorkflow
from simulator import Simulator


def run(coroutine):
    return asyncio.run(coroutine)


class SlowResolveBackend:
    async def resolve_hostname(self, *, hostname: str) -> dict[str, object]:
        await asyncio.sleep(0.02)
        return {
            "hostname": hostname,
            "resolved": True,
            "ip_address": "10.0.0.10",
            "resolver": "DNS-SERVER-01",
        }


class MutateThenWaitBackend:
    def __init__(self) -> None:
        self.state_revision = 0
        self.mutations = 0
        self.mutated = asyncio.Event()

    async def restart_service(
        self,
        *,
        asset_id: object,
        service_name: str,
    ) -> dict[str, object]:
        del asset_id, service_name
        self.mutations += 1
        self.state_revision += 1
        self.mutated.set()
        await asyncio.sleep(10)
        return {
            "success": True,
            "previous_state": ServiceState.STOPPED,
            "new_state": ServiceState.RUNNING,
        }


class WaitThenMutateBackend(MutateThenWaitBackend):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def restart_service(
        self,
        *,
        asset_id: object,
        service_name: str,
    ) -> dict[str, object]:
        del asset_id, service_name
        self.started.set()
        await asyncio.sleep(10)
        self.mutations += 1
        self.state_revision += 1
        return {
            "success": True,
            "previous_state": ServiceState.STOPPED,
            "new_state": ServiceState.RUNNING,
        }


class SuppressCancellationWriteBackend(MutateThenWaitBackend):
    async def restart_service(
        self,
        *,
        asset_id: object,
        service_name: str,
    ) -> dict[str, object]:
        del asset_id, service_name
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            await asyncio.sleep(0.1)
        self.mutations += 1
        self.state_revision += 1
        return {
            "success": True,
            "previous_state": ServiceState.STOPPED,
            "new_state": ServiceState.RUNNING,
        }


class TimeoutResolveSimulator:
    def __init__(self, simulator: Simulator, *, timeouts_before_success: int) -> None:
        self.simulator = simulator
        self.timeouts_before_success = timeouts_before_success
        self.resolve_attempts = 0

    @property
    def state_revision(self) -> int:
        return self.simulator.state_revision

    def __getattr__(self, name: str):
        return getattr(self.simulator, name)

    async def resolve_hostname(self, *, hostname: str) -> object:
        self.resolve_attempts += 1
        if self.resolve_attempts <= self.timeouts_before_success:
            await asyncio.sleep(0.02)
        return self.simulator.resolve_hostname(hostname=hostname)


def fixed_clock() -> datetime:
    return datetime(2026, 7, 27, 12, 0, tzinfo=UTC)


def stale_dns_ticket(simulator: Simulator) -> Ticket:
    raw = next(
        ticket
        for ticket in simulator.tickets.values()
        if ticket["category"] == "dns_failure" and "ACCOUNTING-PC-03" in ticket["description"]
    )
    return Ticket.model_validate(raw)


def simulator_with_runbooks() -> Simulator:
    root = Path(__file__).parents[1] / "knowledge" / "runbooks"
    simulator = Simulator(
        runbook_search=LocalRunbookToolSearch(LocalRunbookIndex.from_directory(root))
    )
    simulator.inject_fault("stale_dns_record")
    return simulator


def approved_restart(
    gateway: ToolGateway,
    *,
    ticket_id,
    payload: dict[str, object],
):
    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=ticket_id,
        requested_by="reliability-remediator",
        reason="Confirmed stopped service in deterministic reliability test",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )
    return approval


def test_gateway_times_out_async_tool_and_audits_failure() -> None:
    audit = InMemoryAuditSink()
    gateway = ToolGateway(
        SlowResolveBackend(),
        audit_sink=audit,
        async_timeout_seconds=0.001,
    )

    with pytest.raises(ToolTimeoutError):
        run(
            gateway.execute(
                "resolve_hostname",
                {"hostname": "sql.internal"},
                ToolExecutionContext(
                    ticket_id=stale_dns_ticket(simulator_with_runbooks()).id,
                    agent_role=AgentRole.INVESTIGATOR,
                    actor_id="investigator-agent",
                ),
            )
        )

    record = audit.records()[0]
    assert record.outcome is ToolCallOutcome.FAILED
    assert record.error_code == "tool_timeout"
    assert record.response_payload["details"]["retryable"] is True
    assert record.response_payload["state_reconciliation_required"] is False


def test_write_timeout_is_indeterminate_and_never_retryable() -> None:
    backend = MutateThenWaitBackend()
    audit = InMemoryAuditSink()
    gateway = ToolGateway(backend, audit_sink=audit, async_timeout_seconds=0.001)
    simulator = simulator_with_runbooks()
    ticket_id = stale_dns_ticket(simulator).id
    payload: dict[str, object] = {
        "asset_id": "10000000-0000-4000-8000-000000000005",
        "service_name": "mssqlserver",
    }
    approval = approved_restart(gateway, ticket_id=ticket_id, payload=payload)

    with pytest.raises(ToolTimeoutError):
        run(
            gateway.execute(
                "restart_service",
                payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="reliability-remediator",
                    approval_id=approval.id,
                ),
            )
        )

    assert backend.mutations == 1
    assert gateway.approvals.get(approval.id).status is ApprovalStatus.CONSUMED
    record = audit.records()[0]
    assert record.outcome is ToolCallOutcome.INDETERMINATE
    assert record.error_code == "tool_timeout"
    assert record.response_payload["details"]["retryable"] is False
    assert record.response_payload["state_reconciliation_required"] is True


def test_external_cancellation_after_write_mutation_is_audited_and_propagated() -> None:
    async def scenario() -> tuple[
        MutateThenWaitBackend,
        InMemoryAuditSink,
        ApprovalStatus,
    ]:
        backend = MutateThenWaitBackend()
        audit = InMemoryAuditSink()
        gateway = ToolGateway(backend, audit_sink=audit, async_timeout_seconds=30)
        simulator = simulator_with_runbooks()
        ticket_id = stale_dns_ticket(simulator).id
        payload: dict[str, object] = {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        }
        approval = approved_restart(gateway, ticket_id=ticket_id, payload=payload)
        task = asyncio.create_task(
            gateway.execute(
                "restart_service",
                payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="reliability-remediator",
                    approval_id=approval.id,
                ),
            )
        )
        await backend.mutated.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return backend, audit, gateway.approvals.get(approval.id).status

    backend, audit, approval_status = run(scenario())

    assert backend.mutations == 1
    assert approval_status is ApprovalStatus.CONSUMED
    record = audit.records()[0]
    assert record.outcome is ToolCallOutcome.INDETERMINATE
    assert record.error_code == "tool_cancelled"
    assert record.response_payload["state_reconciliation_required"] is True


def test_external_cancellation_before_write_mutation_is_still_audited() -> None:
    async def scenario() -> tuple[WaitThenMutateBackend, InMemoryAuditSink]:
        backend = WaitThenMutateBackend()
        audit = InMemoryAuditSink()
        gateway = ToolGateway(backend, audit_sink=audit, async_timeout_seconds=30)
        simulator = simulator_with_runbooks()
        ticket_id = stale_dns_ticket(simulator).id
        payload: dict[str, object] = {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        }
        approval = approved_restart(gateway, ticket_id=ticket_id, payload=payload)
        task = asyncio.create_task(
            gateway.execute(
                "restart_service",
                payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="reliability-remediator",
                    approval_id=approval.id,
                ),
            )
        )
        await backend.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return backend, audit

    backend, audit = run(scenario())

    assert backend.mutations == 0
    record = audit.records()[0]
    assert record.outcome is ToolCallOutcome.INDETERMINATE
    assert record.error_code == "tool_cancelled"
    assert record.response_payload["state_reconciliation_required"] is True


def test_write_deadline_is_not_suppressed_by_backend_cancellation_handling() -> None:
    async def scenario() -> tuple[
        SuppressCancellationWriteBackend,
        InMemoryAuditSink,
        float,
    ]:
        backend = SuppressCancellationWriteBackend()
        audit = InMemoryAuditSink()
        gateway = ToolGateway(backend, audit_sink=audit, async_timeout_seconds=0.001)
        simulator = simulator_with_runbooks()
        ticket_id = stale_dns_ticket(simulator).id
        payload: dict[str, object] = {
            "asset_id": "10000000-0000-4000-8000-000000000005",
            "service_name": "mssqlserver",
        }
        approval = approved_restart(gateway, ticket_id=ticket_id, payload=payload)
        started = asyncio.get_running_loop().time()
        with pytest.raises(ToolTimeoutError):
            await gateway.execute(
                "restart_service",
                payload,
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.REMEDIATOR,
                    actor_id="reliability-remediator",
                    approval_id=approval.id,
                ),
            )
        elapsed = asyncio.get_running_loop().time() - started
        await asyncio.sleep(0.15)
        return backend, audit, elapsed

    backend, audit, elapsed = run(scenario())

    assert elapsed < 0.05
    assert backend.mutations == 1
    record = audit.records()[0]
    assert record.outcome is ToolCallOutcome.INDETERMINATE
    assert record.error_code == "tool_timeout"
    assert record.response_payload["state_reconciliation_required"] is True


def test_invalid_input_redacts_sensitive_fields_and_validation_values() -> None:
    audit = InMemoryAuditSink()
    gateway = ToolGateway(SlowResolveBackend(), audit_sink=audit)
    ticket_id = stale_dns_ticket(simulator_with_runbooks()).id

    with pytest.raises(ToolInputValidationError):
        run(
            gateway.execute(
                "resolve_hostname",
                {
                    "hostname": "sql.internal",
                    "api_key": "SENTINEL-SECRET-MUST-NOT-PERSIST",
                },
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.INVESTIGATOR,
                    actor_id="investigator-agent",
                ),
            )
        )

    serialized = audit.records()[0].model_dump_json()
    assert "SENTINEL-SECRET-MUST-NOT-PERSIST" not in serialized
    assert '"api_key":"[REDACTED]"' in serialized


@pytest.mark.parametrize(
    "key",
    ["apiKey", "accessToken", "clientSecret", "operatorPassword"],
)
def test_invalid_input_redacts_common_camel_case_sensitive_fields(key: str) -> None:
    audit = InMemoryAuditSink()
    gateway = ToolGateway(SlowResolveBackend(), audit_sink=audit)
    ticket_id = stale_dns_ticket(simulator_with_runbooks()).id

    with pytest.raises(ToolInputValidationError):
        run(
            gateway.execute(
                "resolve_hostname",
                {
                    "hostname": "sql.internal",
                    key: "SENTINEL-CAMEL-CASE-SECRET",
                },
                ToolExecutionContext(
                    ticket_id=ticket_id,
                    agent_role=AgentRole.INVESTIGATOR,
                    actor_id="investigator-agent",
                ),
            )
        )

    serialized = audit.records()[0].model_dump_json()
    assert "SENTINEL-CAMEL-CASE-SECRET" not in serialized
    assert "[REDACTED]" in serialized


def test_diagnostic_timeout_retries_once_then_continues() -> None:
    simulator = simulator_with_runbooks()
    backend = TimeoutResolveSimulator(simulator, timeouts_before_success=1)
    audit = InMemoryAuditSink()
    workflow = StaleDnsWorkflow(
        ToolGateway(backend, audit_sink=audit, async_timeout_seconds=0.001),
        clock=fixed_clock,
    )

    result = run(workflow.prepare(stale_dns_ticket(simulator)))

    assert result.status is TicketStatus.AWAITING_APPROVAL
    assert result.diagnostic_tool_calls_used == 4
    assert backend.resolve_attempts == 2
    resolve_records = [
        record for record in audit.records() if record.tool_name == "resolve_hostname"
    ]
    assert [record.outcome for record in resolve_records] == [
        ToolCallOutcome.FAILED,
        ToolCallOutcome.SUCCEEDED,
    ]


def test_exhausted_diagnostic_timeouts_escalate_without_approval_or_mutation() -> None:
    simulator = simulator_with_runbooks()
    original_dns = simulator.dns_records["sql.internal"]
    backend = TimeoutResolveSimulator(simulator, timeouts_before_success=3)
    workflow = StaleDnsWorkflow(
        ToolGateway(backend, async_timeout_seconds=0.001),
        clock=fixed_clock,
        limits=WorkflowRunLimits(max_diagnostic_attempts_per_tool=2),
    )

    result = run(workflow.prepare(stale_dns_ticket(simulator)))

    assert result.status is TicketStatus.ESCALATED
    assert result.approval_id is None
    assert result.escalation_reason == "Diagnostic tool timed out after 2 bounded attempts"
    assert result.diagnostic_tool_calls_used == 3
    assert backend.resolve_attempts == 2
    assert simulator.dns_records["sql.internal"] == original_dns
