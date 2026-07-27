"""Strict public contracts for final, artifact-backed incident reports."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from backend.models import (
    ApprovalRecord,
    ApprovalStatus,
    Diagnosis,
    EvidenceRecord,
    FaultFamily,
    RemediationPlan,
    TicketStatus,
    ToolCallOutcome,
    ToolCallRecord,
    VerificationResult,
)
from backend.models.base import ContractModel, JsonObject
from backend.models.enums import IncidentCategory, Severity
from backend.workflow import DurableRemediationOperation


class IncidentReportDisposition(StrEnum):
    """The only truthful terminal dispositions for a final report."""

    RESOLVED = "resolved"
    ESCALATED = "escalated"
    FAILED = "failed"


class OperationClaimAvailability(StrEnum):
    """Whether the report can attest an irreversible durable dispatch claim."""

    DURABLE = "durable"
    NOT_APPLICABLE = "not_applicable"
    UNAVAILABLE = "unavailable"


class IncidentOperationClaim(ContractModel):
    """Explicit operation-claim provenance without inventing local durability."""

    availability: OperationClaimAvailability
    reason: str = Field(min_length=1)
    operation: DurableRemediationOperation | None = None

    @model_validator(mode="after")
    def availability_matches_operation(self) -> Self:
        if self.availability is OperationClaimAvailability.DURABLE:
            if self.operation is None:
                raise ValueError("durable operation availability requires a claim artifact")
        elif self.operation is not None:
            raise ValueError("non-durable operation provenance cannot contain a claim artifact")
        return self


class IncidentTicketDetails(ContractModel):
    """Immutable source ticket fields without a misleading stale ticket status."""

    id: UUID
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    requester: str = Field(min_length=1)
    affected_asset_id: UUID | None = None
    severity: Severity | None = None
    category: IncidentCategory | None = None
    created_at: datetime


class IncidentReportRemediation(ContractModel):
    """Proposed action and, when attempted, its immutable tool-call record."""

    plan: RemediationPlan
    approved_payload: JsonObject
    tool_call: ToolCallRecord | None = None

    @model_validator(mode="after")
    def tool_call_matches_plan(self) -> Self:
        if self.tool_call is not None:
            if not self.tool_call.state_changing:
                raise ValueError("remediation tool call must be state-changing")
            if self.tool_call.tool_name != self.plan.tool_name:
                raise ValueError("remediation tool call does not match the plan")
            if self.tool_call.request_payload != self.approved_payload:
                raise ValueError("remediation tool call does not match the approved payload")
        return self


class IncidentOutcome(ContractModel):
    """Honest terminal conclusion without implying that escalation is resolution."""

    disposition: IncidentReportDisposition
    summary: str = Field(min_length=1)
    requires_human_follow_up: bool
    escalation_reason: str | None = None

    @model_validator(mode="after")
    def follow_up_matches_disposition(self) -> Self:
        if self.disposition is IncidentReportDisposition.RESOLVED:
            if self.requires_human_follow_up:
                raise ValueError("resolved incidents cannot require escalation follow-up")
            if self.escalation_reason is not None:
                raise ValueError("resolved incidents cannot have an escalation reason")
        else:
            if not self.requires_human_follow_up:
                raise ValueError("non-resolved incidents require human follow-up")
            if not self.escalation_reason:
                raise ValueError("non-resolved incidents require an escalation reason")
        return self


class IncidentAuditReferences(ContractModel):
    """Stable references back to the underlying workflow and tool audit."""

    workflow_revision: int = Field(ge=1)
    transition_revisions: list[int] = Field(min_length=1)
    evidence_ids: list[UUID]
    diagnostic_tool_call_ids: list[UUID]
    remediation_tool_call_id: UUID | None = None
    remediation_operation_id: UUID | None = None

    @model_validator(mode="after")
    def revisions_are_complete_and_ordered(self) -> Self:
        expected = list(range(1, self.workflow_revision + 1))
        if self.transition_revisions != expected:
            raise ValueError("transition revisions must be complete and ordered")
        for values, label in (
            (self.evidence_ids, "evidence"),
            (self.diagnostic_tool_call_ids, "diagnostic tool-call"),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} references must be unique")
        return self


class IncidentReport(ContractModel):
    """Final incident record assembled exclusively from validated artifacts."""

    schema_version: Literal[1] = 1
    ticket: IncidentTicketDetails
    fault_family: FaultFamily
    workflow_status: TicketStatus
    diagnosis: Diagnosis | None = None
    evidence: list[EvidenceRecord]
    remediation: IncidentReportRemediation | None = None
    approval: ApprovalRecord | None = None
    verification: VerificationResult | None = None
    operation_claim: IncidentOperationClaim
    outcome: IncidentOutcome
    audit_references: IncidentAuditReferences
    completed_at: datetime
    generated_at: datetime

    @model_validator(mode="after")
    def artifacts_are_internally_consistent(self) -> Self:
        terminal = {
            TicketStatus.RESOLVED,
            TicketStatus.ESCALATED,
            TicketStatus.FAILED,
        }
        if self.workflow_status not in terminal:
            raise ValueError("final incident report requires a terminal workflow")
        if self.generated_at.tzinfo is None or self.completed_at.tzinfo is None:
            raise ValueError("report timestamps must be timezone-aware")
        if self.generated_at < self.completed_at:
            raise ValueError("report cannot be generated before workflow completion")

        ticket_id = self.ticket.id
        evidence_ids = [item.id for item in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("evidence records must have unique identifiers")
        if any(item.ticket_id != ticket_id for item in self.evidence):
            raise ValueError("evidence belongs to another ticket")
        if self.audit_references.evidence_ids != evidence_ids:
            raise ValueError("audit evidence references do not match report evidence")

        cited_ids: set[UUID] = set()
        if self.diagnosis is not None:
            if self.diagnosis.ticket_id != ticket_id:
                raise ValueError("diagnosis belongs to another ticket")
            cited_ids.update(self.diagnosis.evidence_ids)
        if self.remediation is not None:
            cited_ids.update(self.remediation.plan.evidence_ids)
        if self.verification is not None:
            cited_ids.update(self.verification.evidence_ids)
        if not cited_ids.issubset(set(evidence_ids)):
            raise ValueError("report artifacts cite evidence absent from the report")

        if (self.approval is None) != (self.remediation is None):
            raise ValueError("approval and remediation proposal must appear together")
        if self.approval is not None and self.remediation is not None:
            if self.approval.ticket_id != ticket_id:
                raise ValueError("approval belongs to another ticket")
            if self.approval.tool_name != self.remediation.plan.tool_name:
                raise ValueError("approval tool does not match remediation plan")
            if self.remediation.tool_call is not None:
                call = self.remediation.tool_call
                if call.ticket_id != ticket_id or call.approval_id != self.approval.id:
                    raise ValueError("remediation tool call is not bound to this approval")
                if self.audit_references.remediation_tool_call_id != call.id:
                    raise ValueError("remediation audit reference does not match the tool call")
            elif self.audit_references.remediation_tool_call_id is not None:
                raise ValueError("report references an absent remediation tool call")

        claim = self.operation_claim
        if claim.availability is OperationClaimAvailability.DURABLE:
            operation = claim.operation
            if operation is None or self.approval is None or self.remediation is None:
                raise ValueError("durable claim requires approval and remediation artifacts")
            if (
                operation.ticket_id != ticket_id
                or operation.approval_id != self.approval.id
                or operation.tool_name != self.remediation.plan.tool_name
                or operation.request_payload != self.remediation.approved_payload
            ):
                raise ValueError("durable claim does not match report remediation scope")
            if self.audit_references.remediation_operation_id != operation.id:
                raise ValueError("operation audit reference does not match durable claim")
        elif claim.availability is OperationClaimAvailability.NOT_APPLICABLE:
            if self.remediation is not None and self.remediation.tool_call is not None:
                raise ValueError("executed remediation cannot have a not-applicable claim")
            if self.audit_references.remediation_operation_id is not None:
                raise ValueError("not-applicable claim cannot have an operation reference")
        elif (
            self.remediation is None
            or self.remediation.tool_call is None
            or self.audit_references.remediation_operation_id is not None
        ):
            raise ValueError("unavailable claim must describe an unpersisted remediation attempt")

        disposition = IncidentReportDisposition(self.workflow_status.value)
        if self.outcome.disposition is not disposition:
            raise ValueError("outcome disposition does not match workflow status")
        if self.workflow_status is TicketStatus.RESOLVED:
            if self.diagnosis is None or self.remediation is None or self.approval is None:
                raise ValueError("resolved report requires diagnosis, remediation, and approval")
            if self.approval.status is not ApprovalStatus.CONSUMED:
                raise ValueError("resolved report requires a consumed approval")
            if (
                self.approval.approved_by is None
                or self.approval.approver_level is None
                or self.approval.decided_at is None
                or self.approval.consumed_at is None
            ):
                raise ValueError("resolved report requires a complete human approval decision")
            resolved_call = self.remediation.tool_call
            if resolved_call is None or resolved_call.outcome is not ToolCallOutcome.SUCCEEDED:
                raise ValueError("resolved report requires a successful remediation tool call")
            if self.verification is None or not self.verification.success:
                raise ValueError("resolved report requires successful verification")
        elif self.verification is not None and self.verification.success:
            raise ValueError("non-resolved report cannot contain successful verification")
        return self
