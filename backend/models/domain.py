"""Core OpsPilot domain and audit records."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import Field, IPvAnyAddress, model_validator

from .base import ContractModel, JsonObject
from .enums import (
    AgentRole,
    ApprovalLevel,
    ApprovalStatus,
    AssetType,
    IncidentCategory,
    RiskLevel,
    Severity,
    TicketStatus,
    ToolCallOutcome,
)

NonEmptyString = Annotated[str, Field(min_length=1)]


def utc_now() -> datetime:
    return datetime.now(UTC)


class Ticket(ContractModel):
    id: UUID = Field(default_factory=uuid4)
    title: NonEmptyString
    description: NonEmptyString
    requester: NonEmptyString
    affected_asset_id: UUID | None = None
    status: TicketStatus = TicketStatus.NEW
    severity: Severity | None = None
    category: IncidentCategory | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Asset(ContractModel):
    id: UUID
    hostname: NonEmptyString
    asset_type: AssetType
    ip_address: IPvAnyAddress
    operating_system: NonEmptyString
    owner: str | None = None
    services: list[str] = Field(default_factory=list)


class Diagnosis(ContractModel):
    ticket_id: UUID
    root_cause: NonEmptyString
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[UUID] = Field(min_length=1)
    alternatives_considered: list[str] = Field(default_factory=list)
    needs_escalation: bool


class RemediationPlan(ContractModel):
    action: NonEmptyString
    target_asset_id: UUID
    tool_name: NonEmptyString
    risk_level: RiskLevel
    expected_result: NonEmptyString
    rollback_plan: NonEmptyString
    requires_approval: bool = True
    evidence_ids: list[UUID] = Field(min_length=1)

    @model_validator(mode="after")
    def state_change_requires_approval(self) -> RemediationPlan:
        if not self.requires_approval:
            raise ValueError("Phase 1 remediation plans must require human approval")
        return self


class VerificationResult(ContractModel):
    success: bool
    checks_performed: list[str] = Field(min_length=1)
    evidence_ids: list[UUID] = Field(min_length=1)
    unresolved_conditions: list[str] = Field(default_factory=list)
    recommendation: NonEmptyString

    @model_validator(mode="after")
    def successful_result_has_no_unresolved_conditions(self) -> VerificationResult:
        if self.success and self.unresolved_conditions:
            raise ValueError("successful verification cannot contain unresolved conditions")
        return self


class ApprovalRecord(ContractModel):
    id: UUID = Field(default_factory=uuid4)
    ticket_id: UUID
    tool_name: NonEmptyString
    payload_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_level: RiskLevel
    required_level: ApprovalLevel
    state_revision: int | None = Field(default=None, ge=0)
    requested_by: NonEmptyString
    reason: NonEmptyString
    status: ApprovalStatus = ApprovalStatus.PENDING
    approved_by: str | None = None
    approver_level: ApprovalLevel | None = None
    requested_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None
    expires_at: datetime
    consumed_at: datetime | None = None


class ToolCallRecord(ContractModel):
    id: UUID = Field(default_factory=uuid4)
    ticket_id: UUID
    agent_role: AgentRole
    actor_id: NonEmptyString
    tool_name: NonEmptyString
    request_payload: JsonObject
    response_payload: JsonObject = Field(default_factory=dict)
    duration_ms: int = Field(ge=0)
    state_changing: bool
    risk_level: RiskLevel
    required_approval: ApprovalLevel
    approval_id: UUID | None = None
    approved_by: str | None = None
    outcome: ToolCallOutcome
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
