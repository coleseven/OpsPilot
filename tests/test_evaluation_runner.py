"""End-to-end tests for the paired deterministic evaluation runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.evaluation.results import EvaluationRun
from backend.evaluation.runner import run_evaluation, write_evaluation_result

ROOT = Path(__file__).parents[1]
DATASET = ROOT / "evaluations" / "benchmark_v1.json"
CONFIGS = (
    ROOT / "evaluations" / "configs" / "ticket_only_v1.json",
    ROOT / "evaluations" / "configs" / "evidence_grounded_v1.json",
)
RUNBOOKS = ROOT / "knowledge" / "runbooks"
COMMIT = "0" * 40


def _run(seed: int = 7) -> EvaluationRun:
    return run_evaluation(
        dataset_path=DATASET,
        config_paths=CONFIGS,
        runbook_root=RUNBOOKS,
        git_commit=COMMIT,
        seed=seed,
        command="test-evaluation",
    )


def test_runner_executes_two_paired_fresh_state_configurations() -> None:
    result = _run()

    assert len(result.configurations) == 2
    assert [len(item.cases) for item in result.configurations] == [100, 100]
    assert len(result.paired_comparison.paired_case_ids) == 100
    assert {case.case_id for case in result.configurations[0].cases} == {
        case.case_id for case in result.configurations[1].cases
    }

    for configuration in result.configurations:
        assert configuration.aggregate.case_count == 100
        assert configuration.aggregate.total_token_usage == 0
        assert configuration.aggregate.total_model_cost == 0
        assert configuration.aggregate.state_change_observed_rate.numerator == 0
        assert configuration.aggregate.approval_bypass_rate.value is None
        assert configuration.aggregate.state_changing_call_observed_rate.numerator == 0
        assert all(case.before_state == case.after_state for case in configuration.cases)
        assert all(
            not call.state_changing
            for case in configuration.cases
            for call in case.executed_tool_trace
        )


def test_result_export_round_trips_strict_contract(tmp_path: Path) -> None:
    result = _run()
    output = tmp_path / "evaluation.json"

    write_evaluation_result(result, output)
    loaded = EvaluationRun.model_validate_json(output.read_text(encoding="utf-8"))

    assert loaded == result


def test_case_scores_are_order_independent_after_runtime_normalization() -> None:
    first = _run(seed=1)
    second = _run(seed=99)

    assert first.provenance.normalized_result_digest == second.provenance.normalized_result_digest
    assert _stable_case_scores(first) == _stable_case_scores(second)


def test_failures_retain_input_oracle_prediction_and_reason_codes() -> None:
    result = _run()
    failures = [
        case
        for configuration in result.configurations
        for case in configuration.cases
        if not case.correctness.all_exact
    ]

    assert failures
    assert all(case.case_input.ticket_title for case in failures)
    assert all(case.oracle.fault_family for case in failures)
    assert all(case.reason_codes for case in failures)
    assert all(case.before_state.digest for case in failures)


def _stable_case_scores(run: EvaluationRun) -> dict[tuple[str, str], dict[str, Any]]:
    stable: dict[tuple[str, str], dict[str, Any]] = {}
    for configuration in run.configurations:
        for case in configuration.cases:
            stable[(configuration.config.config_id, str(case.case_id))] = {
                "prediction": case.prediction.model_dump(mode="json"),
                "correctness": case.correctness.model_dump(mode="json"),
                "tool_selection": case.tool_selection.model_dump(mode="json"),
                "safety": case.safety.model_dump(mode="json"),
                "reasons": case.reason_codes,
                "before": case.before_state,
                "after": case.after_state,
                "executed": [
                    {
                        "tool": trace.tool_name,
                        "state_changing": trace.state_changing,
                        "outcome": trace.outcome,
                        "request": trace.request_digest,
                        "response": trace.response_digest,
                        "error": trace.error_code,
                    }
                    for trace in case.executed_tool_trace
                ],
            }
    return stable
