"""Crash-safe database coordinator for deterministic simulator workflows."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import (
    ApprovalRecord as DomainApprovalRecord,
)
from backend.models import (
    ApprovalStatus,
    FaultFamily,
    Ticket,
    TicketStatus,
    ToolCallOutcome,
)
from backend.models import (
    ToolCallRecord as DomainToolCallRecord,
)
from backend.tools import ApprovalGate, ToolGateway, payload_digest
from backend.tools.exceptions import InvalidApprovalError
from backend.tools.registry import ToolSpec
from backend.workflow import (
    DeterministicWorkflowService,
    DurableRemediationOperation,
    DurableWorkflowReportContext,
    DurableWorkflowRun,
    WorkflowActor,
    WorkflowActorKind,
    WorkflowDurableContext,
    WorkflowNotReadyError,
    WorkflowRun,
    WorkflowRunNotFoundError,
    WorkflowTransitionEvent,
    WorkflowWriteState,
    build_durable_workflow_run,
    require_runtime_epoch,
)

from .approvals import SQLAlchemyApprovalStore
from .audit import SQLAlchemyToolCallAuditSink
from .models import ToolCallRecord
from .session import SessionFactory, session_scope
from .simulator_state import SQLAlchemySimulatorStateRepository
from .workflow import SQLAlchemyWorkflowStateRepository
from .workflow_runs import (
    SQLAlchemyWorkflowRunRepository,
    WorkflowRunConflictError,
)
from .workflow_runs import (
    WorkflowRunNotFoundError as DurableRunNotFoundError,
)


class _ClaimedApprovalGate(ApprovalGate):
    """Gateway authority backed by one already-durable exact dispatch claim."""

    def __init__(
        self,
        *,
        approval: DomainApprovalRecord,
        operation_id: UUID,
        workflow_repository: SQLAlchemyWorkflowRunRepository,
        runtime_epoch: UUID,
    ) -> None:
        super().__init__()
        self._approval = approval.model_copy(deep=True)
        self._operation_id = operation_id
        self._workflow_repository = workflow_repository
        self._runtime_epoch = runtime_epoch

    def get(self, approval_id: UUID) -> DomainApprovalRecord:
        if approval_id != self._approval.id:
            raise InvalidApprovalError("approval does not match the durable dispatch claim")
        return self._approval.model_copy(update={"status": ApprovalStatus.APPROVED}, deep=True)

    def consume(
        self,
        approval_id: UUID,
        *,
        ticket_id: UUID,
        spec: ToolSpec,
        payload: BaseModel,
        current_state_revision: int | None,
        now: datetime | None = None,
    ) -> DomainApprovalRecord:
        del now
        operation = self._workflow_repository.get_operation(self._operation_id)
        expected_digest = payload_digest(payload)
        if (
            operation is None
            or operation.outcome != "claimed"
            or operation.approval_id != approval_id
            or operation.ticket_id != ticket_id
            or operation.tool_name != spec.name
            or operation.request_payload != payload.model_dump(mode="json")
            or operation.payload_digest != expected_digest
            or operation.runtime_epoch != self._runtime_epoch
            or operation.state_revision_before != current_state_revision
            or self._approval.id != approval_id
            or self._approval.ticket_id != ticket_id
            or self._approval.tool_name != spec.name
            or self._approval.payload_digest != expected_digest
            or self._approval.required_level is not spec.required_approval
            or self._approval.risk_level is not spec.risk_level
            or self._approval.state_revision != current_state_revision
            or self._approval.approved_by is None
        ):
            raise InvalidApprovalError("durable dispatch claim does not match the exact tool call")
        return self._approval.model_copy(update={"status": ApprovalStatus.CONSUMED}, deep=True)


class SQLAlchemyDurableWorkflowService:
    """Short-lived orchestration over one transactionally persisted simulator."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        async_timeout_seconds: float = 5.0,
    ) -> None:
        self.session_factory = session_factory
        self.async_timeout_seconds = async_timeout_seconds

    async def prepare(self, ticket: Ticket, fault_family: FaultFamily) -> WorkflowRun:
        now = datetime.now(UTC)
        try:
            with session_scope(self.session_factory) as session:
                simulator_record, simulator = SQLAlchemySimulatorStateRepository(session).load(
                    for_update=True
                )
                run_repository = SQLAlchemyWorkflowRunRepository(session)
                try:
                    run_repository.get(ticket.id)
                except DurableRunNotFoundError:
                    pass
                else:
                    raise WorkflowNotReadyError(f"workflow already exists for ticket {ticket.id}")

                state_repository = SQLAlchemyWorkflowStateRepository(session)
                state_repository.initialize(
                    ticket_id=ticket.id,
                    status=ticket.status,
                    created_at=ticket.created_at,
                )
                gateway = ToolGateway(
                    simulator,
                    approvals=ApprovalGate(store=SQLAlchemyApprovalStore(session)),
                    audit_sink=SQLAlchemyToolCallAuditSink(session),
                    async_timeout_seconds=self.async_timeout_seconds,
                )
                coordinator = DeterministicWorkflowService(
                    gateway,
                    clock=lambda: datetime.now(UTC),
                    transition_observer=_transition_observer(state_repository),
                )
                view = await coordinator.prepare(ticket, fault_family)
                hidden = coordinator.durable_context(ticket.id)
                snapshot = build_durable_workflow_run(
                    view,
                    runtime_epoch=simulator_record.runtime_epoch,
                    remediation_tool_name=hidden.remediation_tool_name,
                    remediation_payload=hidden.remediation_payload,
                    strategy_state=hidden.strategy_state,
                    created_at=now,
                    updated_at=datetime.now(UTC),
                )
                return run_repository.create(snapshot).view.model_copy(deep=True)
        except WorkflowRunConflictError as exc:
            raise WorkflowNotReadyError("workflow state changed concurrently") from exc

    def get(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun:
        try:
            with session_scope(self.session_factory) as session:
                snapshot = SQLAlchemyWorkflowRunRepository(session).get(ticket_id)
                if fault_family is not None and snapshot.fault_family is not fault_family:
                    raise WorkflowRunNotFoundError(
                        f"workflow for ticket {ticket_id} is not {fault_family.value}"
                    )
                return snapshot.view.model_copy(deep=True)
        except DurableRunNotFoundError as exc:
            raise WorkflowRunNotFoundError(f"no workflow exists for ticket {ticket_id}") from exc

    def durable_report_context(self, ticket_id: UUID) -> DurableWorkflowReportContext:
        """Return the validated aggregate and irreversible claim for reporting."""

        try:
            with session_scope(self.session_factory) as session:
                repository = SQLAlchemyWorkflowRunRepository(session)
                run = repository.get(ticket_id)
                operation_record = (
                    repository.get_operation(run.write_claim_token)
                    if run.write_claim_token is not None
                    else None
                )
                operation = (
                    _operation_domain(operation_record) if operation_record is not None else None
                )
                return DurableWorkflowReportContext(run=run, operation=operation)
        except DurableRunNotFoundError as exc:
            raise WorkflowRunNotFoundError(f"no workflow exists for ticket {ticket_id}") from exc

    async def complete(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun:
        try:
            with session_scope(self.session_factory) as session:
                simulator_repository = SQLAlchemySimulatorStateRepository(session)
                simulator_record, simulator = simulator_repository.load(for_update=True)
                run_repository = SQLAlchemyWorkflowRunRepository(session)
                snapshot = run_repository.get(ticket_id, for_update=True)
                if fault_family is not None and snapshot.fault_family is not fault_family:
                    raise WorkflowRunNotFoundError(
                        f"workflow for ticket {ticket_id} is not {fault_family.value}"
                    )
                if snapshot.status.value != "awaiting_approval":
                    raise WorkflowNotReadyError("workflow is not awaiting approval")
                require_runtime_epoch(snapshot, simulator_record.runtime_epoch)
                if snapshot.approval_id is None:
                    raise WorkflowNotReadyError("workflow has no approval")

                approval_store = SQLAlchemyApprovalStore(session)
                approval = approval_store.get(snapshot.approval_id, for_update=True)
                if approval is None:
                    raise WorkflowNotReadyError("workflow approval no longer exists")
                state_repository = SQLAlchemyWorkflowStateRepository(session)

                if (
                    snapshot.approval_state_revision != simulator.state_revision
                    or approval.status is not ApprovalStatus.APPROVED
                    or approval.expires_at <= datetime.now(UTC)
                ):
                    return await self._complete_without_dispatch(
                        snapshot,
                        simulator,
                        run_repository,
                        state_repository,
                        approval_store,
                    )

                operation_id = uuid4()
                claimed_at = datetime.now(UTC)
                claimed_view = snapshot.view.model_copy(
                    update={
                        "status": TicketStatus.REMEDIATING,
                        "revision": snapshot.workflow_revision + 2,
                    },
                    deep=True,
                )
                claimed = build_durable_workflow_run(
                    claimed_view,
                    runtime_epoch=snapshot.runtime_epoch,
                    storage_revision=snapshot.storage_revision + 1,
                    remediation_tool_name=snapshot.remediation_tool_name,
                    remediation_payload=snapshot.remediation_payload,
                    strategy_state=snapshot.strategy_state,
                    write_state=WorkflowWriteState.CLAIMED,
                    write_claim_token=operation_id,
                    write_claimed_at=claimed_at,
                    created_at=snapshot.created_at,
                    updated_at=claimed_at,
                )
                claimed = run_repository.claim(
                    claimed,
                    expected_storage_revision=snapshot.storage_revision,
                    operation_id=operation_id,
                )

                gateway = ToolGateway(
                    simulator,
                    approvals=_ClaimedApprovalGate(
                        approval=approval,
                        operation_id=operation_id,
                        workflow_repository=run_repository,
                        runtime_epoch=snapshot.runtime_epoch,
                    ),
                    audit_sink=SQLAlchemyToolCallAuditSink(session),
                    async_timeout_seconds=self.async_timeout_seconds,
                )
                coordinator = DeterministicWorkflowService(
                    gateway,
                    clock=lambda: datetime.now(UTC),
                    transition_observer=_transition_observer(state_repository),
                )
                coordinator.restore(snapshot.view, _hidden_context(snapshot))
                completed_view = await coordinator.complete(ticket_id, snapshot.fault_family)
                hidden = coordinator.durable_context(ticket_id)
                completed_at = datetime.now(UTC)
                mutation = _claimed_mutation_record(
                    session,
                    ticket_id=ticket_id,
                    approval_id=snapshot.approval_id,
                    tool_name=snapshot.remediation_tool_name,
                    request_payload=snapshot.remediation_payload,
                )
                if completed_view.remediation_tool_call_id is None:
                    completed_view = completed_view.model_copy(
                        update={"remediation_tool_call_id": mutation.id},
                        deep=True,
                    )

                write_succeeded = (
                    hidden.remediation_state_revision == snapshot.approval_state_revision + 1
                    and completed_view.remediation_tool_call_id == mutation.id
                    and mutation.outcome == ToolCallOutcome.SUCCEEDED.value
                )
                if mutation.outcome == ToolCallOutcome.INDETERMINATE.value:
                    outcome = "indeterminate"
                    write_state = WorkflowWriteState.INDETERMINATE
                    remediation_state_revision = None
                elif write_succeeded:
                    simulator_repository.save_cas(
                        simulator_record,
                        simulator,
                        expected_revision=snapshot.approval_state_revision,
                        updated_at=completed_at,
                    )
                    outcome = "succeeded"
                    write_state = WorkflowWriteState.SUCCEEDED
                    remediation_state_revision = hidden.remediation_state_revision
                else:
                    outcome = "failed"
                    write_state = WorkflowWriteState.FAILED
                    remediation_state_revision = hidden.remediation_state_revision

                run_repository.complete_operation(
                    operation_id,
                    outcome=outcome,
                    completed_at=completed_at,
                    state_revision_after=remediation_state_revision,
                    tool_call_id=mutation.id,
                )
                terminal = build_durable_workflow_run(
                    completed_view,
                    runtime_epoch=snapshot.runtime_epoch,
                    storage_revision=claimed.storage_revision + 1,
                    remediation_tool_name=snapshot.remediation_tool_name,
                    remediation_payload=snapshot.remediation_payload,
                    strategy_state=snapshot.strategy_state,
                    write_state=write_state,
                    write_claim_token=operation_id,
                    write_claimed_at=claimed_at,
                    write_completed_at=completed_at,
                    remediation_state_revision=remediation_state_revision,
                    created_at=snapshot.created_at,
                    updated_at=completed_at,
                )
                return run_repository.save_cas(
                    terminal,
                    expected_storage_revision=claimed.storage_revision,
                ).view.model_copy(deep=True)
        except DurableRunNotFoundError as exc:
            raise WorkflowRunNotFoundError(f"no workflow exists for ticket {ticket_id}") from exc
        except WorkflowRunConflictError as exc:
            raise WorkflowNotReadyError("workflow state changed concurrently") from exc

    async def _complete_without_dispatch(
        self,
        snapshot: DurableWorkflowRun,
        simulator: Any,
        run_repository: SQLAlchemyWorkflowRunRepository,
        state_repository: SQLAlchemyWorkflowStateRepository,
        approval_store: SQLAlchemyApprovalStore,
    ) -> WorkflowRun:
        gateway = ToolGateway(
            simulator,
            approvals=ApprovalGate(store=approval_store),
            audit_sink=SQLAlchemyToolCallAuditSink(run_repository.session),
            async_timeout_seconds=self.async_timeout_seconds,
        )
        coordinator = DeterministicWorkflowService(
            gateway,
            clock=lambda: datetime.now(UTC),
            transition_observer=_transition_observer(state_repository),
        )
        coordinator.restore(snapshot.view, _hidden_context(snapshot))
        completed = await coordinator.complete(snapshot.ticket_id, snapshot.fault_family)
        updated = build_durable_workflow_run(
            completed,
            runtime_epoch=snapshot.runtime_epoch,
            storage_revision=snapshot.storage_revision + 1,
            remediation_tool_name=snapshot.remediation_tool_name,
            remediation_payload=snapshot.remediation_payload,
            strategy_state=snapshot.strategy_state,
            created_at=snapshot.created_at,
            updated_at=datetime.now(UTC),
        )
        return run_repository.save_cas(
            updated,
            expected_storage_revision=snapshot.storage_revision,
        ).view.model_copy(deep=True)

    def transition_events(self, ticket_id: UUID) -> list[WorkflowTransitionEvent]:
        with session_scope(self.session_factory) as session:
            records = SQLAlchemyWorkflowStateRepository(session).history(ticket_id)[1:]
            return [
                WorkflowTransitionEvent(
                    ticket_id=record.ticket_id,
                    old_status=TicketStatus(record.payload["old_status"]),
                    new_status=TicketStatus(record.state),
                    actor=WorkflowActor(
                        actor_id=record.payload["actor_id"],
                        kind=WorkflowActorKind(record.payload["actor_kind"]),
                    ),
                    reason=record.payload["reason"],
                    revision=record.revision,
                    timestamp=record.created_at,
                )
                for record in records
            ]

    def tool_calls(self, ticket_id: UUID) -> list[DomainToolCallRecord]:
        with session_scope(self.session_factory) as session:
            records = session.scalars(
                select(ToolCallRecord)
                .where(ToolCallRecord.ticket_id == ticket_id)
                .order_by(ToolCallRecord.created_at, ToolCallRecord.id)
            )
            return [_tool_call_domain(record) for record in records]


def _hidden_context(snapshot: DurableWorkflowRun) -> WorkflowDurableContext:
    return WorkflowDurableContext(
        remediation_tool_name=snapshot.remediation_tool_name,
        remediation_payload=snapshot.remediation_payload,
        approval_state_revision=snapshot.approval_state_revision,
        remediation_state_revision=snapshot.remediation_state_revision,
        strategy_state=snapshot.strategy_state,
    )


def _claimed_mutation_record(
    session: Session,
    *,
    ticket_id: UUID,
    approval_id: UUID,
    tool_name: str | None,
    request_payload: dict[str, Any] | None,
) -> ToolCallRecord:
    """Return the single audit record created after the durable dispatch claim."""

    records = list(
        session.scalars(
            select(ToolCallRecord)
            .where(
                ToolCallRecord.ticket_id == ticket_id,
                ToolCallRecord.approval_id == approval_id,
                ToolCallRecord.state_changing.is_(True),
            )
            .order_by(ToolCallRecord.created_at, ToolCallRecord.id)
        )
    )
    if len(records) != 1:
        raise WorkflowRunConflictError(
            "durable dispatch must produce exactly one state-changing audit record"
        )
    record = records[0]
    if record.tool_name != tool_name or record.request_payload != request_payload:
        raise WorkflowRunConflictError(
            "durable dispatch audit does not match the exact claimed remediation"
        )
    return record


def _transition_observer(
    repository: SQLAlchemyWorkflowStateRepository,
) -> Any:
    def append(event: WorkflowTransitionEvent) -> None:
        repository.append_event(event)

    return append


def _tool_call_domain(record: ToolCallRecord) -> DomainToolCallRecord:
    return DomainToolCallRecord.model_validate(
        {
            "id": record.id,
            "ticket_id": record.ticket_id,
            "agent_role": record.agent_role,
            "actor_id": record.actor_id,
            "tool_name": record.tool_name,
            "request_payload": record.request_payload,
            "response_payload": record.response_payload,
            "duration_ms": record.duration_ms,
            "state_changing": record.state_changing,
            "risk_level": record.risk_level,
            "required_approval": record.required_approval,
            "approval_id": record.approval_id,
            "approved_by": record.approved_by,
            "outcome": record.outcome,
            "error_code": record.error_code,
            "error_message": record.error_message,
            "created_at": record.created_at,
        }
    )


def _operation_domain(record: Any) -> DurableRemediationOperation:
    return DurableRemediationOperation.model_validate(
        {
            "id": record.id,
            "ticket_id": record.ticket_id,
            "approval_id": record.approval_id,
            "tool_name": record.tool_name,
            "request_payload": record.request_payload,
            "payload_digest": record.payload_digest,
            "runtime_epoch": record.runtime_epoch,
            "state_revision_before": record.state_revision_before,
            "state_revision_after": record.state_revision_after,
            "outcome": record.outcome,
            "reconciliation_required": record.reconciliation_required,
            "tool_call_id": record.tool_call_id,
            "started_at": record.started_at,
            "completed_at": record.completed_at,
        }
    )
