"""Strict artifacts exchanged by the deterministic incident workflow."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from .base import ContractModel, JsonObject
from .domain import utc_now
from .enums import AgentRole, IncidentCategory, Severity

NonEmptyString = Annotated[str, Field(min_length=1)]


class TriageResult(ContractModel):
    """Validated classification produced before investigation begins."""

    ticket_id: UUID
    category: IncidentCategory
    severity: Severity
    affected_asset_id: UUID | None
    requires_immediate_escalation: bool = False
    missing_information: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def escalation_has_a_reason(self) -> Self:
        if self.requires_immediate_escalation and not self.missing_information:
            raise ValueError("immediate escalation requires missing-information reasons")
        return self


class EvidenceRecord(ContractModel):
    """One immutable observation linked to an audited tool call."""

    id: UUID = Field(default_factory=uuid4)
    ticket_id: UUID
    tool_call_id: UUID
    source_tool: NonEmptyString
    collected_by: AgentRole
    simulator_revision: int = Field(ge=0)
    summary: NonEmptyString
    data: JsonObject
    observed_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def collector_is_diagnostic(self) -> Self:
        if self.collected_by not in {AgentRole.INVESTIGATOR, AgentRole.VERIFIER}:
            raise ValueError("evidence must be collected by an investigator or verifier")
        return self


class InvestigationResult(ContractModel):
    """Bounded investigation output that cites every supporting observation."""

    ticket_id: UUID
    hypothesis: NonEmptyString
    evidence_ids: list[UUID] = Field(min_length=1)
    tool_calls_used: int = Field(ge=1)
    needs_escalation: bool = False
    unresolved_questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def escalation_has_unresolved_questions(self) -> Self:
        if self.needs_escalation and not self.unresolved_questions:
            raise ValueError("escalated investigation requires unresolved questions")
        return self


class WorkflowRunLimits(ContractModel):
    """Deterministic safety budgets for one workflow run."""

    max_diagnostic_tool_calls: int = Field(default=12, ge=1, le=20)
    max_diagnostic_attempts_per_tool: int = Field(default=2, ge=1, le=3)
    max_remediation_attempts: int = Field(default=1, ge=1, le=1)
