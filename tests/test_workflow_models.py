from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.models import (
    AgentRole,
    EvidenceRecord,
    IncidentCategory,
    InvestigationResult,
    Severity,
    TriageResult,
    WorkflowRunLimits,
)


def test_triage_escalation_requires_a_concrete_reason() -> None:
    with pytest.raises(ValidationError, match="missing-information"):
        TriageResult(
            ticket_id=uuid4(),
            category=IncidentCategory.DNS_FAILURE,
            severity=Severity.HIGH,
            affected_asset_id=None,
            requires_immediate_escalation=True,
        )


def test_only_diagnostic_roles_can_create_evidence() -> None:
    with pytest.raises(ValidationError, match="investigator or verifier"):
        EvidenceRecord(
            ticket_id=uuid4(),
            tool_call_id=uuid4(),
            source_tool="resolve_hostname",
            collected_by=AgentRole.REMEDIATOR,
            simulator_revision=1,
            summary="A remediation output is not independent evidence.",
            data={},
        )


def test_investigation_requires_evidence_and_escalation_reason() -> None:
    with pytest.raises(ValidationError):
        InvestigationResult(
            ticket_id=uuid4(),
            hypothesis="DNS may be stale",
            evidence_ids=[],
            tool_calls_used=1,
        )

    with pytest.raises(ValidationError, match="unresolved questions"):
        InvestigationResult(
            ticket_id=uuid4(),
            hypothesis="Evidence conflicts",
            evidence_ids=[uuid4()],
            tool_calls_used=2,
            needs_escalation=True,
        )


def test_workflow_limits_are_bounded() -> None:
    assert WorkflowRunLimits().max_diagnostic_tool_calls == 12
    with pytest.raises(ValidationError):
        WorkflowRunLimits(max_diagnostic_tool_calls=21)
