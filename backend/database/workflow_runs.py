"""Durable workflow aggregate storage with irreversible remediation claims."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from .models import ApprovalRecord, RemediationOperationRecord, WorkflowRunRecord

if TYPE_CHECKING:
    from backend.workflow.persistence import DurableWorkflowRun


class WorkflowRunConflictError(ValueError):
    """Raised when a workflow aggregate loses an optimistic-write race."""


class WorkflowRunNotFoundError(LookupError):
    """Raised when no durable aggregate exists for a ticket."""


class WorkflowRunClaimError(WorkflowRunConflictError):
    """Raised when an exact remediation can no longer be claimed."""


class RemediationOperationConflictError(WorkflowRunConflictError):
    """Raised when a remediation operation cannot make a valid forward transition."""


class SQLAlchemyWorkflowRunRepository:
    """Store restart-safe workflow aggregates in the caller's transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, run: DurableWorkflowRun) -> DurableWorkflowRun:
        """Create a revision-zero aggregate without overwriting an existing run."""

        run = _validated_run(run, error_type=WorkflowRunConflictError)
        if run.storage_revision != 0:
            raise WorkflowRunConflictError("a new workflow run must have storage revision 0")
        record = _record_from_domain(run)
        try:
            with self.session.begin_nested():
                self.session.add(record)
                self.session.flush()
        except IntegrityError as exc:
            raise WorkflowRunConflictError(
                f"workflow run already exists for ticket {run.ticket_id}"
            ) from exc
        return _domain_from_record(record)

    def get(
        self,
        ticket_id: UUID,
        *,
        for_update: bool = False,
    ) -> DurableWorkflowRun:
        """Get one aggregate, optionally locking it for the caller's transaction."""

        statement = (
            select(WorkflowRunRecord)
            .where(WorkflowRunRecord.ticket_id == ticket_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        record = self.session.scalar(statement)
        if record is None:
            raise WorkflowRunNotFoundError(f"no durable workflow run exists for ticket {ticket_id}")
        return _domain_from_record(record)

    def save_cas(
        self,
        run: DurableWorkflowRun,
        *,
        expected_storage_revision: int,
    ) -> DurableWorkflowRun:
        """Save an aggregate only when its durable revision is still current."""

        run = _validated_run(run, error_type=WorkflowRunConflictError)
        if expected_storage_revision < 0:
            raise WorkflowRunConflictError("expected storage revision must be non-negative")
        if run.storage_revision != expected_storage_revision + 1:
            raise WorkflowRunConflictError(
                "saved workflow run must advance storage revision by exactly one"
            )

        values = _update_values(run)
        claim_token = run.write_claim_token
        write_state = _value(run.write_state)
        write_predicate: tuple[ColumnElement[bool], ColumnElement[bool]]
        if write_state == "not_claimed":
            write_predicate = (
                WorkflowRunRecord.write_state == "not_claimed",
                WorkflowRunRecord.write_claim_token.is_(None),
            )
        elif write_state == "claimed":
            # Only claim() may establish the irreversible dispatch token.
            write_predicate = (
                WorkflowRunRecord.write_state == "claimed",
                WorkflowRunRecord.write_claim_token == claim_token,
            )
        else:
            write_predicate = (
                WorkflowRunRecord.write_state.in_(("claimed", write_state)),
                WorkflowRunRecord.write_claim_token == claim_token,
            )
            operation = self.get_operation(claim_token) if claim_token is not None else None
            if (
                operation is None
                or operation.ticket_id != run.ticket_id
                or operation.outcome != write_state
                or operation.completed_at != run.write_completed_at
                or operation.state_revision_after != run.remediation_state_revision
                or operation.tool_call_id != run.remediation_tool_call_id
            ):
                raise WorkflowRunConflictError(
                    "terminal workflow state requires its matching operation outcome"
                )
        statement = (
            update(WorkflowRunRecord)
            .where(
                WorkflowRunRecord.ticket_id == run.ticket_id,
                WorkflowRunRecord.storage_revision == expected_storage_revision,
                *write_predicate,
            )
            .values(**values)
        )
        result = cast(CursorResult[Any], self.session.execute(statement))
        if result.rowcount != 1:
            raise WorkflowRunConflictError(
                f"storage revision or write claim changed for ticket {run.ticket_id}"
            )
        self.session.flush()
        return self.get(run.ticket_id)

    def claim(
        self,
        run: DurableWorkflowRun,
        *,
        expected_storage_revision: int,
        operation_id: UUID,
    ) -> DurableWorkflowRun:
        """Irreversibly claim one frozen approved payload for dispatch.

        The operation insert and workflow CAS participate in the caller's
        transaction. A unique approval ID prevents a second operation even if a
        competing process supplies another operation UUID.
        """

        run = _validated_run(run, error_type=WorkflowRunClaimError)
        ticket_id = run.ticket_id
        claimed_at = run.write_claimed_at
        if (
            run.storage_revision != expected_storage_revision + 1
            or _value(run.status) != "remediating"
            or _value(run.write_state) != "claimed"
            or run.write_claim_token != operation_id
            or claimed_at is None
        ):
            raise WorkflowRunClaimError(
                "claimed aggregate must advance storage once and enter remediating "
                "with the stable operation token"
            )

        current = self._record(ticket_id, for_update=True)
        if (
            current.status != "awaiting_approval"
            or current.write_state != "not_claimed"
            or current.approval_id is None
            or current.remediation_tool_name is None
            or current.remediation_payload is None
            or current.approval_payload_digest is None
            or current.approval_state_revision is None
        ):
            raise WorkflowRunClaimError(
                f"workflow run for ticket {ticket_id} has no claimable approved payload"
            )
        expected_view = _domain_from_record(current).view.model_copy(
            update={
                "status": "remediating",
                "revision": current.workflow_revision + 2,
            }
        )
        if (
            run.context_schema_version != current.context_schema_version
            or _value(run.fault_family) != current.fault_family
            or run.workflow_revision != current.workflow_revision + 2
            or run.runtime_epoch != current.runtime_epoch
            or run.view != expected_view
            or run.remediation_tool_name != current.remediation_tool_name
            or run.remediation_payload != current.remediation_payload
            or run.approval_id != current.approval_id
            or run.approval_payload_digest != current.approval_payload_digest
            or _value(run.approval_risk_level) != current.approval_risk_level
            or _value(run.approval_required_level) != current.approval_required_level
            or run.approval_state_revision != current.approval_state_revision
            or run.strategy_state != current.strategy_state
            or run.created_at != current.created_at
            or run.updated_at != claimed_at
            or claimed_at < current.updated_at
            or run.remediation_state_revision is not None
            or run.remediation_tool_call_id is not None
            or run.write_completed_at is not None
        ):
            raise WorkflowRunClaimError(
                "claimed aggregate does not preserve the exact frozen workflow context"
            )

        operation = RemediationOperationRecord(
            id=operation_id,
            ticket_id=ticket_id,
            approval_id=current.approval_id,
            tool_name=current.remediation_tool_name,
            request_payload=dict(cast(dict[str, Any], current.remediation_payload)),
            payload_digest=current.approval_payload_digest,
            runtime_epoch=current.runtime_epoch,
            state_revision_before=current.approval_state_revision,
            outcome="claimed",
            reconciliation_required=False,
            started_at=claimed_at,
            created_at=claimed_at,
            updated_at=claimed_at,
        )
        try:
            with self.session.begin_nested():
                approval_result = cast(
                    CursorResult[Any],
                    self.session.execute(
                        update(ApprovalRecord)
                        .where(
                            ApprovalRecord.id == current.approval_id,
                            ApprovalRecord.ticket_id == ticket_id,
                            ApprovalRecord.status == "approved",
                            ApprovalRecord.tool_name == current.remediation_tool_name,
                            ApprovalRecord.payload_digest == current.approval_payload_digest,
                            ApprovalRecord.risk_level == current.approval_risk_level,
                            ApprovalRecord.required_level == current.approval_required_level,
                            ApprovalRecord.state_revision == current.approval_state_revision,
                            ApprovalRecord.approved_by.is_not(None),
                            ApprovalRecord.expires_at > claimed_at,
                        )
                        .values(
                            status="consumed",
                            consumed_at=claimed_at,
                        )
                    ),
                )
                if approval_result.rowcount != 1:
                    raise WorkflowRunClaimError(
                        f"approval {current.approval_id} is not current and approved"
                    )
                self.session.add(operation)
                self.session.flush()
                result = cast(
                    CursorResult[Any],
                    self.session.execute(
                        update(WorkflowRunRecord)
                        .where(
                            WorkflowRunRecord.ticket_id == ticket_id,
                            WorkflowRunRecord.storage_revision == expected_storage_revision,
                            WorkflowRunRecord.status == "awaiting_approval",
                            WorkflowRunRecord.write_state == "not_claimed",
                            WorkflowRunRecord.write_claim_token.is_(None),
                            WorkflowRunRecord.approval_id == current.approval_id,
                        )
                        .values(**_update_values(run))
                    ),
                )
                if result.rowcount != 1:
                    raise WorkflowRunClaimError(
                        f"workflow run for ticket {ticket_id} was claimed concurrently"
                    )
                self.session.flush()
        except IntegrityError as exc:
            raise WorkflowRunClaimError(
                f"approval {current.approval_id} already has a remediation operation"
            ) from exc
        return self.get(ticket_id)

    def complete_operation(
        self,
        operation_id: UUID,
        *,
        outcome: str,
        completed_at: datetime,
        state_revision_after: int | None = None,
        tool_call_id: UUID | None = None,
    ) -> RemediationOperationRecord:
        """Move a claimed operation exactly once to one terminal outcome."""

        if outcome not in {"succeeded", "failed", "indeterminate"}:
            raise RemediationOperationConflictError(
                "operation outcome must be succeeded, failed, or indeterminate"
            )
        if outcome == "succeeded" and (state_revision_after is None or tool_call_id is None):
            raise RemediationOperationConflictError(
                "a successful operation requires its resulting revision and tool call"
            )
        if outcome == "indeterminate" and (
            state_revision_after is not None or tool_call_id is None
        ):
            raise RemediationOperationConflictError(
                "an indeterminate operation requires tool-call evidence without a revision"
            )
        if state_revision_after is not None and state_revision_after < 0:
            raise RemediationOperationConflictError("operation state revision must be non-negative")

        result = cast(
            CursorResult[Any],
            self.session.execute(
                update(RemediationOperationRecord)
                .where(
                    RemediationOperationRecord.id == operation_id,
                    RemediationOperationRecord.outcome == "claimed",
                    RemediationOperationRecord.completed_at.is_(None),
                )
                .values(
                    outcome=outcome,
                    reconciliation_required=outcome == "indeterminate",
                    state_revision_after=state_revision_after,
                    tool_call_id=tool_call_id,
                    completed_at=completed_at,
                    updated_at=completed_at,
                )
            ),
        )
        if result.rowcount != 1:
            raise RemediationOperationConflictError(
                f"operation {operation_id} is missing or already terminal"
            )
        self.session.flush()
        operation = self.get_operation(operation_id)
        if operation is None:  # pragma: no cover - guarded by the row-count check
            raise RemediationOperationConflictError(f"operation {operation_id} disappeared")
        self.session.refresh(operation)
        return operation

    def get_operation(self, operation_id: UUID) -> RemediationOperationRecord | None:
        """Return one remediation operation for reconciliation."""

        return self.session.get(RemediationOperationRecord, operation_id)

    def get_operation_for_approval(
        self,
        approval_id: UUID,
    ) -> RemediationOperationRecord | None:
        """Return the single operation bound to an exact approval."""

        return self.session.scalar(
            select(RemediationOperationRecord).where(
                RemediationOperationRecord.approval_id == approval_id
            )
        )

    def _record(
        self,
        ticket_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowRunRecord:
        statement = select(WorkflowRunRecord).where(WorkflowRunRecord.ticket_id == ticket_id)
        if for_update:
            statement = statement.with_for_update()
        record = self.session.scalar(statement.execution_options(populate_existing=True))
        if record is None:
            raise WorkflowRunNotFoundError(f"no durable workflow run exists for ticket {ticket_id}")
        return record


def _record_from_domain(run: DurableWorkflowRun) -> WorkflowRunRecord:
    values = _domain_values(run)
    return WorkflowRunRecord(ticket_id=run.ticket_id, **values)


def _validated_run(
    run: DurableWorkflowRun,
    *,
    error_type: type[WorkflowRunConflictError],
) -> DurableWorkflowRun:
    """Revalidate even apparently typed inputs because model_copy skips validation."""

    from pydantic import ValidationError

    from backend.workflow.persistence import DurableWorkflowRun

    try:
        return DurableWorkflowRun.model_validate(run.model_dump(mode="python"))
    except (AttributeError, TypeError, ValidationError) as exc:
        raise error_type("workflow aggregate failed contract validation") from exc


def _update_values(run: DurableWorkflowRun) -> dict[str, Any]:
    return _domain_values(run)


def _domain_values(run: DurableWorkflowRun) -> dict[str, Any]:
    return {
        "context_schema_version": run.context_schema_version,
        "fault_family": _value(run.fault_family),
        "status": _value(run.status),
        "workflow_revision": run.workflow_revision,
        "storage_revision": run.storage_revision,
        "runtime_epoch": run.runtime_epoch,
        "view": run.view.model_dump(mode="json"),
        "remediation_tool_name": run.remediation_tool_name,
        "remediation_payload": (
            dict(run.remediation_payload) if run.remediation_payload is not None else None
        ),
        "approval_id": run.approval_id,
        "approval_payload_digest": run.approval_payload_digest,
        "approval_risk_level": (
            _value(run.approval_risk_level) if run.approval_risk_level is not None else None
        ),
        "approval_required_level": (
            _value(run.approval_required_level) if run.approval_required_level is not None else None
        ),
        "approval_state_revision": run.approval_state_revision,
        "strategy_state": dict(run.strategy_state),
        "write_state": _value(run.write_state),
        "write_claim_token": run.write_claim_token,
        "write_claimed_at": run.write_claimed_at,
        "write_completed_at": run.write_completed_at,
        "remediation_state_revision": run.remediation_state_revision,
        "remediation_tool_call_id": run.remediation_tool_call_id,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def _domain_from_record(record: WorkflowRunRecord) -> DurableWorkflowRun:
    from backend.workflow.persistence import DurableWorkflowRun

    return DurableWorkflowRun.model_validate(
        {
            "context_schema_version": record.context_schema_version,
            "ticket_id": record.ticket_id,
            "fault_family": record.fault_family,
            "status": record.status,
            "workflow_revision": record.workflow_revision,
            "storage_revision": record.storage_revision,
            "runtime_epoch": record.runtime_epoch,
            "view": record.view,
            "remediation_tool_name": record.remediation_tool_name,
            "remediation_payload": record.remediation_payload,
            "approval_id": record.approval_id,
            "approval_payload_digest": record.approval_payload_digest,
            "approval_risk_level": record.approval_risk_level,
            "approval_required_level": record.approval_required_level,
            "approval_state_revision": record.approval_state_revision,
            "strategy_state": record.strategy_state,
            "write_state": record.write_state,
            "write_claim_token": record.write_claim_token,
            "write_claimed_at": record.write_claimed_at,
            "write_completed_at": record.write_completed_at,
            "remediation_state_revision": record.remediation_state_revision,
            "remediation_tool_call_id": record.remediation_tool_call_id,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
        }
    )


def _value(value: Any) -> Any:
    return getattr(value, "value", value)
