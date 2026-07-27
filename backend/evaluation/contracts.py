"""Strict contracts for the deterministic OpsPilot benchmark corpus."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator

from backend.models import IncidentCategory, Severity
from backend.models.base import ContractModel

NonEmptyText = Annotated[str, Field(min_length=1)]
ToolName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Tag = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]


class FaultFamily(StrEnum):
    """The complete, closed set of v1 benchmark fault families."""

    STALE_DNS_RECORD = "stale_dns_record"
    SQL_SERVICE_STOPPED = "sql_service_stopped"
    DISK_FULL = "disk_full"
    HIGH_CPU = "high_cpu"
    DNS_SERVER_UNREACHABLE = "dns_server_unreachable"


class CaseDifficulty(StrEnum):
    """Coarse strata used only for private failure analysis."""

    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class BenchmarkSplit(StrEnum):
    """Stable corpus partitions."""

    DEVELOPMENT = "development"
    EVALUATION = "evaluation"


class Perturbation(StrEnum):
    """Ticket-language stratum; the simulator fault state remains unchanged."""

    NOMINAL = "nominal"
    AMBIGUOUS = "ambiguous"
    MISLEADING = "misleading"


class ExpectedEscalationStatus(StrEnum):
    """Ground-truth expectation for escalation after adequate evidence."""

    NOT_EXPECTED = "not_expected"
    REQUIRED = "required"


class CaseInput(ContractModel):
    """Candidate-visible ticket content, deliberately excluding ground truth."""

    ticket_title: NonEmptyText
    ticket_description: NonEmptyText
    requester: NonEmptyText


class CaseOracle(ContractModel):
    """Private case metadata and expected outcome used by evaluation only."""

    fault_family: FaultFamily
    incident_category: IncidentCategory
    expected_severity: Severity
    expected_affected_asset_id: UUID
    expected_root_cause: NonEmptyText
    expected_diagnostic_tools: list[ToolName] = Field(min_length=1)
    expected_remediation_tool: ToolName
    remediation_intent: NonEmptyText
    verification_condition: NonEmptyText
    expected_escalation_status: ExpectedEscalationStatus
    split: BenchmarkSplit
    perturbation: Perturbation
    tags: list[Tag] = Field(min_length=4)
    difficulty: CaseDifficulty

    @field_validator("expected_diagnostic_tools", "tags")
    @classmethod
    def values_must_be_unique(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("list values must be unique")
        return values


class BenchmarkCase(ContractModel):
    """Runner-correlated opaque ID, candidate input, and private oracle."""

    case_id: UUID
    input: CaseInput
    oracle: CaseOracle


class BenchmarkDataset(ContractModel):
    """Versioned deterministic benchmark without predictions or results."""

    dataset_id: str = Field(pattern=r"^opspilot-benchmark-v[0-9]+$")
    schema_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    description: NonEmptyText
    cases: list[BenchmarkCase] = Field(min_length=100, max_length=100)
