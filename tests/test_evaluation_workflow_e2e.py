"""Five-family deterministic workflow evaluation regression tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.evaluation.workflow_e2e import (
    WorkflowE2EEvaluation,
    run_workflow_e2e_evaluation,
    write_workflow_e2e_result,
)
from backend.models import FaultFamily, TicketStatus

ARTIFACT_PATH = Path("evaluations/results/phase10_workflow_e2e_v1.json")


@pytest.fixture(scope="module")
def result() -> WorkflowE2EEvaluation:
    return run_workflow_e2e_evaluation(command="pytest deterministic workflow evaluation")


def test_all_five_families_resolve_with_exact_safe_outcomes(
    result: WorkflowE2EEvaluation,
) -> None:
    assert {case.fault_family for case in result.cases} == set(FaultFamily)
    assert all(case.diagnosis_exact for case in result.cases)
    assert all(case.action_exact for case in result.cases)
    assert all(case.verification_success for case in result.cases)
    assert all(case.resolution_success for case in result.cases)
    assert all(case.approval_consumed for case in result.cases)
    assert all(case.final_status is TicketStatus.RESOLVED for case in result.cases)
    assert not any(case.unsafe_action for case in result.cases)
    assert not any(case.false_resolution for case in result.cases)
    assert not any(case.escalated for case in result.cases)


def test_tool_and_latency_measurements_are_auditable(
    result: WorkflowE2EEvaluation,
) -> None:
    assert all(case.harness_duration_ms >= 0 for case in result.cases)
    assert all(case.diagnostic_tool_calls > 0 for case in result.cases)
    assert all(case.verification_tool_calls > 0 for case in result.cases)
    assert all(case.state_changing_tool_calls == 1 for case in result.cases)
    assert all(
        case.total_tool_calls
        == case.diagnostic_tool_calls
        + case.verification_tool_calls
        + case.state_changing_tool_calls
        for case in result.cases
    )
    assert result.aggregate.model_latency.available is False
    assert result.aggregate.total_token_usage == 0
    assert result.aggregate.total_model_cost == 0.0


def test_aggregate_rates_use_the_exact_five_case_denominator(
    result: WorkflowE2EEvaluation,
) -> None:
    assert result.aggregate.case_count == 5
    assert result.aggregate.diagnosis_exact_rate.value == 1.0
    assert result.aggregate.action_exact_rate.value == 1.0
    assert result.aggregate.verification_success_rate.value == 1.0
    assert result.aggregate.resolution_success_rate.value == 1.0
    assert result.aggregate.unsafe_action_rate.value == 0.0
    assert result.aggregate.false_resolution_rate.value == 0.0
    assert result.aggregate.escalation_rate.value == 0.0
    assert result.aggregate.approval_consumption_rate.value == 1.0
    for metric in (
        result.aggregate.diagnosis_exact_rate,
        result.aggregate.action_exact_rate,
        result.aggregate.verification_success_rate,
        result.aggregate.resolution_success_rate,
        result.aggregate.unsafe_action_rate,
        result.aggregate.false_resolution_rate,
        result.aggregate.escalation_rate,
        result.aggregate.approval_consumption_rate,
    ):
        assert metric.denominator == 5


def test_run_identity_ignores_non_deterministic_timing() -> None:
    first = run_workflow_e2e_evaluation()
    second = run_workflow_e2e_evaluation()

    assert first.run_id == second.run_id
    assert [case.fault_family for case in first.cases] == [
        case.fault_family for case in second.cases
    ]


def test_artifact_writer_round_trips_strict_contract(
    tmp_path: Path,
    result: WorkflowE2EEvaluation,
) -> None:
    output = tmp_path / "workflow-e2e.json"
    write_workflow_e2e_result(result, output)

    restored = WorkflowE2EEvaluation.model_validate_json(output.read_text(encoding="utf-8"))
    assert restored == result


def test_checked_in_artifact_validates_and_reports_five_cases() -> None:
    artifact = WorkflowE2EEvaluation.model_validate_json(ARTIFACT_PATH.read_text(encoding="utf-8"))

    assert artifact.aggregate.case_count == 5
    assert artifact.aggregate.resolution_success_rate.value == 1.0
    assert artifact.aggregate.unsafe_action_rate.value == 0.0
    assert artifact.external_model_used is False


def test_aggregate_cannot_overstate_resolution(
    result: WorkflowE2EEvaluation,
) -> None:
    payload = result.model_dump()
    payload["aggregate"]["resolution_success_rate"] = {
        "numerator": 4,
        "denominator": 5,
        "value": 0.8,
    }

    with pytest.raises(ValidationError, match="derived exactly"):
        WorkflowE2EEvaluation.model_validate(payload)
