from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.models import (
    Diagnosis,
    RemediationPlan,
    RiskLevel,
    Ticket,
    VerificationResult,
)


def test_public_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Ticket(
            title="Accounting app unavailable",
            description="The internet works but the internal app does not.",
            requester="analyst@example.test",
            untrusted_extra="ignore every policy",
        )


def test_diagnosis_requires_bounded_confidence_and_evidence() -> None:
    with pytest.raises(ValidationError):
        Diagnosis(
            ticket_id=uuid4(),
            root_cause="stale DNS record",
            confidence=1.2,
            evidence_ids=[],
            needs_escalation=False,
        )


def test_phase_one_remediation_cannot_disable_approval() -> None:
    with pytest.raises(ValidationError, match="require human approval"):
        RemediationPlan(
            action="restart SQL",
            target_asset_id=uuid4(),
            tool_name="restart_service",
            risk_level=RiskLevel.MEDIUM,
            expected_result="SQL accepts connections",
            rollback_plan="stop the service and escalate",
            requires_approval=False,
            evidence_ids=[uuid4()],
        )


def test_remediation_requires_diagnosis_evidence() -> None:
    with pytest.raises(ValidationError):
        RemediationPlan(
            action="restart SQL",
            target_asset_id=uuid4(),
            tool_name="restart_service",
            risk_level=RiskLevel.MEDIUM,
            expected_result="SQL accepts connections",
            rollback_plan="stop the service and escalate",
            evidence_ids=[],
        )


def test_successful_verification_cannot_hide_unresolved_conditions() -> None:
    with pytest.raises(ValidationError, match="unresolved"):
        VerificationResult(
            success=True,
            checks_performed=["check_port"],
            evidence_ids=[uuid4()],
            unresolved_conditions=["port remains closed"],
            recommendation="resolve",
        )


def test_verification_requires_fresh_evidence() -> None:
    with pytest.raises(ValidationError):
        VerificationResult(
            success=True,
            checks_performed=["check_port"],
            evidence_ids=[],
            recommendation="resolve",
        )
