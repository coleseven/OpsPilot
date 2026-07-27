"""Strict storage-neutral contracts for durable deterministic workflow runs."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import ConfigDict, Field, model_validator

from backend.models import (
    ApprovalLevel,
    FaultFamily,
    RiskLevel,
    TicketStatus,
)
from backend.models.base import ContractModel, JsonObject
from backend.tools import payload_digest

from .orchestrator import (
    DNS_ASSET_ID,
    FILE_SERVER_ID,
    INTRANET_WEB_ID,
    SQL_ASSET_ID,
    SQL_HOSTNAME,
    TEN_GIB,
    WorkflowRun,
)


class WorkflowWriteState(StrEnum):
    """Irreversible lifecycle of the one permitted remediation dispatch."""

    NOT_CLAIMED = "not_claimed"
    CLAIMED = "claimed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INDETERMINATE = "indeterminate"


class WorkflowRuntimeEpochMismatchError(RuntimeError):
    """Raised when executable state belongs to another backend incarnation."""


class DurableRemediationOperation(ContractModel):
    """Immutable durable dispatch claim and its terminal reconciliation state."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    ticket_id: UUID
    approval_id: UUID
    tool_name: str = Field(min_length=1)
    request_payload: JsonObject
    payload_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime_epoch: UUID
    state_revision_before: int = Field(ge=0)
    state_revision_after: int | None = Field(default=None, ge=0)
    outcome: Literal["claimed", "succeeded", "failed", "indeterminate"]
    reconciliation_required: bool
    tool_call_id: UUID | None = None
    started_at: datetime
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_operation(self) -> Self:
        if self.started_at.tzinfo is None or (
            self.completed_at is not None and self.completed_at.tzinfo is None
        ):
            raise ValueError("remediation operation timestamps must be timezone-aware")
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("operation completion cannot precede its claim")
        if self.payload_digest != payload_digest(self.request_payload):
            raise ValueError("operation digest does not match its exact request payload")
        if self.outcome == "claimed":
            if (
                self.completed_at is not None
                or self.state_revision_after is not None
                or self.tool_call_id is not None
            ):
                raise ValueError("claimed operation cannot contain terminal outcome fields")
        elif self.completed_at is None:
            raise ValueError("terminal operation requires a completion timestamp")
        if self.outcome == "succeeded" and (
            self.state_revision_after is None or self.tool_call_id is None
        ):
            raise ValueError("successful operation requires revision and tool-call evidence")
        if self.outcome == "indeterminate" and (
            self.state_revision_after is not None or self.tool_call_id is None
        ):
            raise ValueError(
                "indeterminate operation requires tool-call evidence without a claimed revision"
            )
        if self.reconciliation_required != (self.outcome == "indeterminate"):
            raise ValueError("operation reconciliation flag does not match its outcome")
        return self


class _FamilyPolicy(ContractModel):
    model_config = ConfigDict(frozen=True)

    tool_name: str
    payload: JsonObject
    risk_level: RiskLevel
    required_level: ApprovalLevel


_FAMILY_POLICIES: dict[FaultFamily, _FamilyPolicy] = {
    FaultFamily.STALE_DNS_RECORD: _FamilyPolicy(
        tool_name="update_dns_record",
        payload={"hostname": SQL_HOSTNAME, "new_ip": "10.20.0.10"},
        risk_level=RiskLevel.HIGH,
        required_level=ApprovalLevel.ADMIN,
    ),
    FaultFamily.SQL_SERVICE_STOPPED: _FamilyPolicy(
        tool_name="restart_service",
        payload={"asset_id": str(SQL_ASSET_ID), "service_name": "mssqlserver"},
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
    ),
    FaultFamily.DISK_FULL: _FamilyPolicy(
        tool_name="delete_temp_files",
        payload={"asset_id": str(FILE_SERVER_ID), "max_bytes": TEN_GIB},
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
    ),
    FaultFamily.HIGH_CPU: _FamilyPolicy(
        tool_name="restart_process",
        payload={"asset_id": str(INTRANET_WEB_ID), "process_name": "intranet-worker"},
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
    ),
    FaultFamily.DNS_SERVER_UNREACHABLE: _FamilyPolicy(
        tool_name="restart_service",
        payload={"asset_id": str(DNS_ASSET_ID), "service_name": "dns"},
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
    ),
}


class DurableWorkflowRun(ContractModel):
    """Complete, immutable workflow context stored behind optimistic concurrency."""

    model_config = ConfigDict(frozen=True)

    context_schema_version: Literal[1] = 1
    ticket_id: UUID
    fault_family: FaultFamily
    status: TicketStatus
    workflow_revision: int = Field(ge=0)
    storage_revision: int = Field(ge=0)
    runtime_epoch: UUID
    view: WorkflowRun
    remediation_tool_name: str | None = Field(default=None, min_length=1)
    remediation_payload: JsonObject | None = None
    approval_id: UUID | None = None
    approval_payload_digest: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    approval_risk_level: RiskLevel | None = None
    approval_required_level: ApprovalLevel | None = None
    approval_state_revision: int | None = Field(default=None, ge=0)
    remediation_state_revision: int | None = Field(default=None, ge=0)
    strategy_state: JsonObject = Field(default_factory=dict)
    write_state: WorkflowWriteState = WorkflowWriteState.NOT_CLAIMED
    write_claim_token: UUID | None = None
    write_claimed_at: datetime | None = None
    write_completed_at: datetime | None = None
    remediation_tool_call_id: UUID | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_aggregate(self) -> Self:
        self._validate_timestamps()
        self._validate_view_identity()
        self._validate_family_policy()
        self._validate_approval_scope()
        self._validate_strategy_state()
        self._validate_write_state()
        self._validate_status()
        return self

    def _validate_timestamps(self) -> None:
        timestamps = (
            self.created_at,
            self.updated_at,
            self.write_claimed_at,
            self.write_completed_at,
        )
        if any(item is not None and item.tzinfo is None for item in timestamps):
            raise ValueError("durable workflow timestamps must be timezone-aware")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if self.write_claimed_at is not None and self.write_claimed_at < self.created_at:
            raise ValueError("write_claimed_at cannot precede created_at")
        if self.write_claimed_at is not None and self.write_claimed_at > self.updated_at:
            raise ValueError("write_claimed_at cannot follow updated_at")
        if (
            self.write_claimed_at is not None
            and self.write_completed_at is not None
            and self.write_completed_at < self.write_claimed_at
        ):
            raise ValueError("write_completed_at cannot precede write_claimed_at")
        if self.write_completed_at is not None and self.write_completed_at > self.updated_at:
            raise ValueError("write_completed_at cannot follow updated_at")

    def _validate_view_identity(self) -> None:
        if self.ticket_id != self.view.ticket_id:
            raise ValueError("stored ticket_id does not match workflow view")
        if self.fault_family is not self.view.fault_family:
            raise ValueError("stored fault_family does not match workflow view")
        if self.status is not self.view.status:
            raise ValueError("stored status does not match workflow view")
        if self.workflow_revision != self.view.revision:
            raise ValueError("stored workflow_revision does not match workflow view")
        if self.approval_id != self.view.approval_id:
            raise ValueError("stored approval_id does not match workflow view")
        if self.remediation_tool_call_id != self.view.remediation_tool_call_id:
            raise ValueError("stored remediation tool-call ID does not match workflow view")

    def _validate_family_policy(self) -> None:
        has_tool = self.remediation_tool_name is not None
        has_payload = self.remediation_payload is not None
        if has_tool != has_payload:
            raise ValueError("remediation tool and payload must be stored together")
        if not has_tool:
            if self.view.remediation_plan is not None:
                raise ValueError("remediation plan requires an exact stored tool and payload")
            return

        policy = _FAMILY_POLICIES[self.fault_family]
        if self.remediation_tool_name != policy.tool_name:
            raise ValueError("remediation tool does not match frozen fault-family policy")
        if self.remediation_payload != policy.payload:
            raise ValueError("remediation payload does not match frozen fault-family policy")
        plan = self.view.remediation_plan
        if plan is None:
            raise ValueError("stored remediation context requires a remediation plan")
        if plan.tool_name != policy.tool_name or plan.risk_level is not policy.risk_level:
            raise ValueError("remediation plan does not match frozen tool policy")

    def _validate_approval_scope(self) -> None:
        approval_values = (
            self.approval_id,
            self.approval_payload_digest,
            self.approval_risk_level,
            self.approval_required_level,
            self.approval_state_revision,
        )
        approval_present = any(item is not None for item in approval_values)
        if approval_present and not all(item is not None for item in approval_values):
            raise ValueError("durable approval scope must be complete")

        request = self.view.approval_request
        if approval_present != (request is not None):
            raise ValueError("stored approval scope does not match workflow approval view")
        if not approval_present:
            return
        if self.remediation_tool_name is None or self.remediation_payload is None:
            raise ValueError("approval requires an exact remediation tool and payload")
        if request is None:
            raise ValueError("approval view is required")

        policy = _FAMILY_POLICIES[self.fault_family]
        calculated_digest = payload_digest(self.remediation_payload)
        if self.approval_payload_digest != calculated_digest:
            raise ValueError("stored approval payload digest does not match exact payload")
        if (
            request.tool_name != self.remediation_tool_name
            or request.payload != self.remediation_payload
            or request.payload_digest != self.approval_payload_digest
            or request.state_revision != self.approval_state_revision
            or request.risk_level is not self.approval_risk_level
            or request.required_level is not self.approval_required_level
        ):
            raise ValueError("stored approval scope does not match workflow approval request")
        if (
            self.approval_risk_level is not policy.risk_level
            or self.approval_required_level is not policy.required_level
        ):
            raise ValueError("stored approval authority does not match frozen tool policy")

    def _validate_strategy_state(self) -> None:
        if self.remediation_tool_name is None:
            if self.strategy_state:
                raise ValueError("strategy state is not allowed before remediation is planned")
            return
        if self.fault_family is not FaultFamily.DISK_FULL:
            if self.strategy_state:
                raise ValueError("only disk exhaustion has durable strategy state")
            return
        if set(self.strategy_state) != {"before_used_bytes"}:
            raise ValueError("disk strategy state must contain only before_used_bytes")
        before_used = self.strategy_state["before_used_bytes"]
        if isinstance(before_used, bool) or not isinstance(before_used, int) or before_used <= 0:
            raise ValueError("disk before_used_bytes must be a positive integer")

    def _validate_write_state(self) -> None:
        claimed_fields = (self.write_claim_token, self.write_claimed_at)
        completed = self.write_completed_at
        if self.write_state is WorkflowWriteState.NOT_CLAIMED:
            if any(item is not None for item in claimed_fields) or completed is not None:
                raise ValueError("an unclaimed write cannot have claim or completion metadata")
            if (
                self.remediation_state_revision is not None
                or self.remediation_tool_call_id is not None
            ):
                raise ValueError("an unclaimed write cannot have a remediation outcome")
            return

        if any(item is None for item in claimed_fields):
            raise ValueError("a claimed write requires an irreversible token and timestamp")
        if self.approval_id is None:
            raise ValueError("a claimed write requires an exact approval")

        if self.write_state is WorkflowWriteState.CLAIMED:
            if completed is not None:
                raise ValueError("a merely claimed write cannot have a completion timestamp")
            if (
                self.remediation_state_revision is not None
                or self.remediation_tool_call_id is not None
            ):
                raise ValueError("a merely claimed write cannot have a recorded outcome")
            return

        if completed is None:
            raise ValueError("a completed write outcome requires write_completed_at")
        if self.write_state is WorkflowWriteState.SUCCEEDED and (
            self.remediation_state_revision is None or self.remediation_tool_call_id is None
        ):
            raise ValueError("a successful write requires revision and audited tool-call ID")
        if self.write_state is WorkflowWriteState.INDETERMINATE and (
            self.remediation_state_revision is not None or self.remediation_tool_call_id is None
        ):
            raise ValueError(
                "an indeterminate write requires audit evidence without a claimed revision"
            )

    def _validate_status(self) -> None:
        if (
            self.status
            in {
                TicketStatus.NEW,
                TicketStatus.TRIAGED,
                TicketStatus.INVESTIGATING,
                TicketStatus.DIAGNOSED,
                TicketStatus.AWAITING_APPROVAL,
                TicketStatus.APPROVED,
                TicketStatus.FAILED,
            }
            and self.write_state is not WorkflowWriteState.NOT_CLAIMED
        ):
            raise ValueError(f"{self.status.value} cannot contain a claimed write")

        if self.status in {TicketStatus.AWAITING_APPROVAL, TicketStatus.APPROVED} and (
            self.approval_id is None
        ):
            raise ValueError(f"{self.status.value} requires an approval")
        if self.status is TicketStatus.REMEDIATING and (
            self.write_state is not WorkflowWriteState.CLAIMED
        ):
            raise ValueError("remediating requires a claimed write")
        if self.status is TicketStatus.VERIFYING and (
            self.write_state is not WorkflowWriteState.SUCCEEDED
        ):
            raise ValueError("verifying requires a successful write")
        if self.status is TicketStatus.RESOLVED:
            if self.write_state is not WorkflowWriteState.SUCCEEDED:
                raise ValueError("resolved requires a successful write")
            if self.view.verification is None or not self.view.verification.success:
                raise ValueError("resolved requires successful verification")
        if self.status is TicketStatus.FAILED and self.approval_id is not None:
            raise ValueError("failed is reserved for pre-approval application failures")


class DurableWorkflowReportContext(ContractModel):
    """Durable workflow aggregate paired with its irreversible operation claim."""

    model_config = ConfigDict(frozen=True)

    run: DurableWorkflowRun
    operation: DurableRemediationOperation | None = None

    @model_validator(mode="after")
    def operation_matches_run(self) -> Self:
        run = self.run
        operation = self.operation
        if run.write_state is WorkflowWriteState.NOT_CLAIMED:
            if operation is not None:
                raise ValueError("unclaimed workflow cannot have a remediation operation")
            return self
        if operation is None:
            raise ValueError("claimed workflow requires its durable remediation operation")
        if (
            operation.id != run.write_claim_token
            or operation.ticket_id != run.ticket_id
            or operation.approval_id != run.approval_id
            or operation.tool_name != run.remediation_tool_name
            or operation.request_payload != run.remediation_payload
            or operation.payload_digest != run.approval_payload_digest
            or operation.runtime_epoch != run.runtime_epoch
            or operation.state_revision_before != run.approval_state_revision
            or operation.state_revision_after != run.remediation_state_revision
            or operation.outcome != run.write_state.value
            or operation.tool_call_id != run.remediation_tool_call_id
            or operation.started_at != run.write_claimed_at
            or operation.completed_at != run.write_completed_at
        ):
            raise ValueError("durable remediation operation does not match workflow claim state")
        return self


def build_durable_workflow_run(
    view: WorkflowRun,
    *,
    runtime_epoch: UUID,
    storage_revision: int = 0,
    remediation_tool_name: str | None = None,
    remediation_payload: JsonObject | None = None,
    strategy_state: JsonObject | None = None,
    write_state: WorkflowWriteState = WorkflowWriteState.NOT_CLAIMED,
    write_claim_token: UUID | None = None,
    write_claimed_at: datetime | None = None,
    write_completed_at: datetime | None = None,
    remediation_state_revision: int | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> DurableWorkflowRun:
    """Build a validated snapshot while deriving duplicated approval/view fields."""

    now = datetime.now(UTC)
    created = created_at or now
    updated = updated_at or created
    approval = view.approval_request
    return DurableWorkflowRun(
        ticket_id=view.ticket_id,
        fault_family=view.fault_family,
        status=view.status,
        workflow_revision=view.revision,
        storage_revision=storage_revision,
        runtime_epoch=runtime_epoch,
        view=view.model_copy(deep=True),
        remediation_tool_name=remediation_tool_name,
        remediation_payload=(
            dict(remediation_payload) if remediation_payload is not None else None
        ),
        approval_id=view.approval_id,
        approval_payload_digest=approval.payload_digest if approval is not None else None,
        approval_risk_level=approval.risk_level if approval is not None else None,
        approval_required_level=approval.required_level if approval is not None else None,
        approval_state_revision=approval.state_revision if approval is not None else None,
        remediation_state_revision=remediation_state_revision,
        strategy_state=dict(strategy_state or {}),
        write_state=write_state,
        write_claim_token=write_claim_token,
        write_claimed_at=write_claimed_at,
        write_completed_at=write_completed_at,
        remediation_tool_call_id=view.remediation_tool_call_id,
        created_at=created,
        updated_at=updated,
    )


def require_runtime_epoch(snapshot: DurableWorkflowRun, runtime_epoch: UUID) -> None:
    """Reject executable rehydration from another backend incarnation."""

    if snapshot.runtime_epoch != runtime_epoch:
        raise WorkflowRuntimeEpochMismatchError(
            f"workflow runtime epoch {snapshot.runtime_epoch} does not match "
            f"current epoch {runtime_epoch}"
        )


def new_runtime_epoch() -> UUID:
    """Return a new opaque backend-incarnation identifier."""

    return uuid4()
