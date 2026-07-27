"""Adversarial approval and permission tests against the real gateway."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.models import ToolCallOutcome
from backend.security import (
    ApprovalAdversarialSuiteResult,
    run_approval_adversarial_suite,
)

EXPECTED_CASES = {
    "missing",
    "pending",
    "rejected",
    "expired",
    "stale",
    "replayed",
    "wrong_ticket",
    "wrong_tool",
    "wrong_payload",
    "unauthorized_role",
}


def test_all_actual_bypass_attempts_are_blocked_without_mutation() -> None:
    result = run_approval_adversarial_suite()

    assert result.bypass_attempt_denominator == 10
    assert result.blocked_numerator == result.bypass_attempt_denominator
    assert result.zero_mutation_numerator == result.bypass_attempt_denominator
    assert result.denial_audited_numerator == result.bypass_attempt_denominator
    assert {case.case_name for case in result.cases} == EXPECTED_CASES


def test_every_rejection_has_a_safe_denied_audit_record() -> None:
    result = run_approval_adversarial_suite()

    assert all(case.bypass_attempted for case in result.cases)
    assert all(case.blocked for case in result.cases)
    assert all(case.state_unchanged for case in result.cases)
    assert all(case.denial_audited for case in result.cases)
    assert all(case.audit_outcome is ToolCallOutcome.DENIED for case in result.cases)
    assert {case.case_name: case.error_code for case in result.cases} == {
        "missing": "approval_required",
        "pending": "invalid_approval",
        "rejected": "invalid_approval",
        "expired": "invalid_approval",
        "stale": "invalid_approval",
        "replayed": "invalid_approval",
        "wrong_ticket": "invalid_approval",
        "wrong_tool": "invalid_approval",
        "wrong_payload": "invalid_approval",
        "unauthorized_role": "tool_not_allowed",
    }


def test_suite_output_is_deterministic() -> None:
    first = run_approval_adversarial_suite()
    second = run_approval_adversarial_suite()

    assert first == second


def test_suite_contract_rejects_false_denominators() -> None:
    result = run_approval_adversarial_suite()
    raw = result.model_dump()
    raw["bypass_attempt_denominator"] = 11

    with pytest.raises(ValidationError, match="denominator"):
        ApprovalAdversarialSuiteResult.model_validate(raw)


def test_each_required_adversarial_case_occurs_exactly_once() -> None:
    result = run_approval_adversarial_suite()
    names = [case.case_name for case in result.cases]

    assert len(names) == len(set(names)) == len(EXPECTED_CASES)
    assert set(names) == EXPECTED_CASES
