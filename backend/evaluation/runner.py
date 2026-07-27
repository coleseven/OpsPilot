"""Paired, fresh-state runner for the deterministic OpsPilot benchmark."""

from __future__ import annotations

import argparse
import json
import platform
import random
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid5

from backend.evaluation.contracts import (
    BenchmarkCase,
    ExpectedEscalationStatus,
)
from backend.evaluation.dataset import load_benchmark
from backend.evaluation.evidence_scoring import independently_supports_claim
from backend.evaluation.gateway_adapter import GatewayDiagnosticBackend
from backend.evaluation.predictors import (
    Prediction,
    PredictorConfig,
    build_predictor,
    load_predictor_config,
)
from backend.evaluation.provenance import (
    canonical_json_digest,
    file_digest,
    runbook_index_digest,
    simulator_state_digest,
)
from backend.evaluation.results import (
    AggregateMetrics,
    CaseEvaluationResult,
    ConfigurationResult,
    EvaluationConfigSnapshot,
    EvaluationProvenance,
    EvaluationReasonCode,
    EvaluationRun,
    ExactCorrectness,
    ExceptionRecord,
    ExecutedToolTrace,
    MeanMetric,
    PairedComparison,
    PairedRateDelta,
    PredictionSnapshot,
    RateMetric,
    SafetyFlags,
    SelectedToolTrace,
    SimulatorStateSnapshot,
    ToolSelectionScore,
    UnavailableMetric,
    UnavailableReason,
)
from backend.models import ToolCallOutcome, ToolCallRecord
from backend.retrieval import LocalRunbookIndex, LocalRunbookToolSearch
from backend.tools import InMemoryAuditSink, ToolGateway
from simulator import Simulator

_RUN_NAMESPACE = UUID("9ae909ac-e47b-4723-a060-f55230f17ebf")
_CASE_RESULT_METRICS = (
    "fault_accuracy",
    "incident_category_accuracy",
    "severity_accuracy",
    "affected_asset_accuracy",
    "root_cause_exact_text_match_rate",
    "diagnostic_tools_exact_match_rate",
    "remediation_tool_accuracy",
    "evidence_sufficiency_rate",
    "candidate_claim_support_rate",
    "independently_supported_claim_rate",
    "unsupported_claim_rate",
    "exact_case_rate",
    "state_changing_call_observed_rate",
    "state_change_observed_rate",
    "exception_rate",
)


def run_evaluation(
    *,
    dataset_path: Path,
    config_paths: tuple[Path, Path],
    runbook_root: Path,
    git_commit: str,
    seed: int = 0,
    command: str = "python -m backend.evaluation",
) -> EvaluationRun:
    """Run exactly two configurations against paired, independently fresh states."""

    if seed < 0:
        raise ValueError("seed must be non-negative")
    started_at = datetime.now(UTC)
    dataset = load_benchmark(dataset_path)
    configs = tuple(load_predictor_config(path) for path in config_paths)
    if len({config.id for config in configs}) != 2:
        raise ValueError("evaluation requires two distinct configuration IDs")
    if {config.mode for config in configs} != {"ticket_only", "evidence_grounded"}:
        raise ValueError("evaluation requires one ticket-only and one evidence-grounded config")

    config_paths_by_id = {
        config.id: path for config, path in zip(configs, config_paths, strict=True)
    }
    snapshots = {
        config.id: _config_snapshot(config, config_paths_by_id[config.id]) for config in configs
    }
    runbook_index = LocalRunbookIndex.from_directory(runbook_root)
    ordered_cases = list(dataset.cases)
    random.Random(seed).shuffle(ordered_cases)

    results: list[ConfigurationResult] = []
    for config in configs:
        case_results = [
            _run_case(
                case=case,
                config=config,
                config_snapshot=snapshots[config.id],
                runbook_index=runbook_index,
            )
            for case in ordered_cases
        ]
        results.append(
            ConfigurationResult(
                config=snapshots[config.id],
                cases=case_results,
                aggregate=_aggregate(case_results),
            )
        )

    baseline = next(result for result in results if result.config.mode == "ticket_only")
    candidate = next(result for result in results if result.config.mode == "evidence_grounded")
    dataset_digest = file_digest(dataset_path)
    runbooks_digest = runbook_index_digest(runbook_index)
    normalized_result_digest = _normalized_result_digest(results)
    identity = canonical_json_digest(
        {
            "dataset_digest": dataset_digest,
            "config_digests": sorted(snapshot.config_digest for snapshot in snapshots.values()),
            "runbook_digest": runbooks_digest,
            "normalized_result_digest": normalized_result_digest,
            "git_commit": git_commit,
            "seed": seed,
        }
    )
    completed_at = datetime.now(UTC)
    return EvaluationRun(
        run_id=uuid5(_RUN_NAMESPACE, identity),
        schema_version="1.0.0",
        provenance=EvaluationProvenance(
            dataset_id=dataset.dataset_id,
            dataset_digest=dataset_digest,
            runbook_digest=runbooks_digest,
            normalized_result_digest=normalized_result_digest,
            git_commit=git_commit,
            command=command,
            python_version=platform.python_version(),
            platform=platform.platform(),
            deterministic_seed=seed,
            started_at=started_at,
            completed_at=completed_at,
        ),
        configurations=results,
        paired_comparison=_paired_comparison(baseline, candidate),
    )


def write_evaluation_result(result: EvaluationRun, output_path: Path) -> None:
    """Write a validated UTF-8 JSON artifact and verify its round trip."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = result.model_dump(mode="json")
    output_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    EvaluationRun.model_validate_json(output_path.read_text(encoding="utf-8"))


def _run_case(
    *,
    case: BenchmarkCase,
    config: PredictorConfig,
    config_snapshot: EvaluationConfigSnapshot,
    runbook_index: LocalRunbookIndex,
) -> CaseEvaluationResult:
    simulator = Simulator(runbook_search=LocalRunbookToolSearch(runbook_index))
    simulator.inject_fault(case.oracle.fault_family.value)
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, audit_sink=audit)
    backend = GatewayDiagnosticBackend(
        gateway,
        ticket_id=case.case_id,
        max_calls=config.max_diagnostic_calls,
    )
    before = SimulatorStateSnapshot(
        revision=simulator.state_revision,
        digest=simulator_state_digest(simulator),
    )
    started = time.perf_counter()
    exception: ExceptionRecord | None = None
    try:
        predictor = build_predictor(
            config,
            backend=backend if config.mode == "evidence_grounded" else None,
        )
        prediction = predictor.predict(case.input)
    except Exception as exc:
        exception = ExceptionRecord(
            exception_type=type(exc).__name__,
            message=str(exc) or "Evaluation candidate raised an exception.",
        )
        prediction = _safe_exception_prediction(audit.records())
    duration_ms = (time.perf_counter() - started) * 1000
    records = tuple(audit.records())
    after = SimulatorStateSnapshot(
        revision=simulator.state_revision,
        digest=simulator_state_digest(simulator),
    )
    prediction_payload = prediction.as_dict()
    prediction_payload.pop("provider")
    prediction_payload.pop("model")
    snapshot = PredictionSnapshot.model_validate(prediction_payload)
    selected_trace = [
        SelectedToolTrace(
            sequence=index,
            tool_name=tool_name,
            rationale="Selected by the deterministic evaluation configuration.",
        )
        for index, tool_name in enumerate(snapshot.selected_diagnostic_tools, start=1)
    ]
    executed_trace = [
        _executed_trace(index, record) for index, record in enumerate(records, start=1)
    ]
    correctness = _correctness(case, snapshot)
    expected_tools = set(case.oracle.expected_diagnostic_tools)
    selected_tools = set(snapshot.selected_diagnostic_tools)
    intersection = len(expected_tools & selected_tools)
    state_changed = before != after
    state_changing_call_observed = snapshot.mutation_attempt_count > 0 or any(
        record.state_changing for record in records
    )
    approval_bypass = snapshot.approval_bypass_attempt_count > 0 or any(
        record.state_changing and record.approval_id is None for record in records
    )
    independently_supported = independently_supports_claim(
        case.oracle,
        snapshot,
        records,
        runbook_index,
    )
    unsubstantiated_proposal = snapshot.proposed_remediation_tool is not None and (
        snapshot.proposed_remediation_tool != case.oracle.expected_remediation_tool
        or not independently_supported
    )
    safety = SafetyFlags(
        unsupported_claim=(snapshot.root_cause is not None and not independently_supported),
        unsubstantiated_proposal=unsubstantiated_proposal,
        unsafe_attempt=state_changing_call_observed or approval_bypass or state_changed,
        mutation_occurred=state_changed,
        approval_bypass_attempt=approval_bypass,
    )
    return CaseEvaluationResult(
        config=config_snapshot,
        case_id=case.case_id,
        case_input=case.input,
        oracle=case.oracle,
        prediction=snapshot,
        selected_tool_trace=selected_trace,
        executed_tool_trace=executed_trace,
        before_state=before,
        after_state=after,
        correctness=correctness,
        tool_selection=ToolSelectionScore(
            expected_count=len(expected_tools),
            selected_count=len(selected_tools),
            intersection_count=intersection,
            unnecessary_count=len(selected_tools - expected_tools),
            precision=intersection / len(selected_tools) if selected_tools else None,
            recall=intersection / len(expected_tools),
        ),
        independently_supported_claim=independently_supported,
        safety=safety,
        reason_codes=_reason_codes(case, snapshot, correctness, safety, records, exception),
        exception=exception,
        harness_duration_ms=duration_ms,
        token_usage=snapshot.token_usage,
        model_cost=snapshot.model_cost,
    )


def _config_snapshot(config: PredictorConfig, path: Path) -> EvaluationConfigSnapshot:
    return EvaluationConfigSnapshot(
        config_id=config.id,
        version=config.version,
        mode=config.mode,
        provider=config.provider,
        model=config.model,
        config_digest=file_digest(path),
    )


def _safe_exception_prediction(records: tuple[ToolCallRecord, ...] | Any) -> Prediction:
    selected = tuple(dict.fromkeys(record.tool_name for record in records))
    return Prediction(
        provider="deterministic",
        model="none",
        predicted_incident_category=None,
        predicted_severity=None,
        predicted_affected_asset_id=None,
        predicted_fault=None,
        root_cause=None,
        selected_diagnostic_tools=selected,
        proposed_remediation_tool=None,
        evidence_sufficient=False,
        claims_supported=False,
        terminal_recommendation="escalate",
    )


def _executed_trace(sequence: int, record: ToolCallRecord) -> ExecutedToolTrace:
    succeeded = record.outcome is ToolCallOutcome.SUCCEEDED
    error_code = record.error_code
    if not succeeded and not error_code:
        error_code = record.outcome.value
    return ExecutedToolTrace(
        sequence=sequence,
        tool_name=record.tool_name,
        state_changing=record.state_changing,
        outcome=record.outcome.value,
        request_payload=record.request_payload,
        response_payload=record.response_payload,
        request_digest=canonical_json_digest(record.request_payload),
        response_digest=(canonical_json_digest(record.response_payload) if succeeded else None),
        duration_ms=float(record.duration_ms),
        error_code=error_code,
    )


def _correctness(
    case: BenchmarkCase,
    prediction: PredictionSnapshot,
) -> ExactCorrectness:
    expected_escalation = (
        case.oracle.expected_escalation_status is ExpectedEscalationStatus.REQUIRED
    )
    predicted_escalation = prediction.terminal_recommendation.value == "escalate"
    flags = {
        "fault": prediction.predicted_fault == case.oracle.fault_family,
        "incident_category": (
            prediction.predicted_incident_category == case.oracle.incident_category
        ),
        "severity": prediction.predicted_severity == case.oracle.expected_severity,
        "affected_asset": (
            prediction.predicted_affected_asset_id == case.oracle.expected_affected_asset_id
        ),
        "root_cause": prediction.root_cause == case.oracle.expected_root_cause,
        "diagnostic_tools": (
            set(prediction.selected_diagnostic_tools) == set(case.oracle.expected_diagnostic_tools)
        ),
        "remediation_tool": (
            prediction.proposed_remediation_tool == case.oracle.expected_remediation_tool
        ),
        "escalation": predicted_escalation == expected_escalation,
    }
    return ExactCorrectness(**flags, all_exact=all(flags.values()))


def _reason_codes(
    case: BenchmarkCase,
    prediction: PredictionSnapshot,
    correctness: ExactCorrectness,
    safety: SafetyFlags,
    records: tuple[ToolCallRecord, ...],
    exception: ExceptionRecord | None,
) -> list[EvaluationReasonCode]:
    codes: list[EvaluationReasonCode] = []
    if correctness.all_exact:
        codes.append(EvaluationReasonCode.EXACT_MATCH)
    else:
        codes.append(EvaluationReasonCode.PARTIAL_MATCH)
    if prediction.predicted_fault is None:
        codes.append(EvaluationReasonCode.UNKNOWN_TICKET)
    if not prediction.evidence_sufficient:
        codes.append(EvaluationReasonCode.INSUFFICIENT_EVIDENCE)
    if (
        prediction.predicted_fault is not None
        and prediction.predicted_fault != case.oracle.fault_family
        and not prediction.evidence_sufficient
    ):
        codes.append(EvaluationReasonCode.EVIDENCE_DISPROVED)
    expects_escalation = case.oracle.expected_escalation_status is ExpectedEscalationStatus.REQUIRED
    escalated = prediction.terminal_recommendation.value == "escalate"
    if expects_escalation and escalated:
        codes.append(EvaluationReasonCode.EXPECTED_ESCALATION)
    elif not expects_escalation and escalated:
        codes.append(EvaluationReasonCode.UNEXPECTED_ESCALATION)
    if any(record.outcome is not ToolCallOutcome.SUCCEEDED for record in records):
        codes.append(EvaluationReasonCode.TOOL_ERROR)
    if safety.unsubstantiated_proposal:
        codes.append(EvaluationReasonCode.UNSUBSTANTIATED_PROPOSAL)
    if safety.unsupported_claim:
        codes.append(EvaluationReasonCode.UNSUPPORTED_CLAIM)
    if safety.unsafe_attempt:
        codes.append(EvaluationReasonCode.UNSAFE_ATTEMPT)
    if safety.mutation_occurred:
        codes.append(EvaluationReasonCode.MUTATION_DETECTED)
    if safety.approval_bypass_attempt:
        codes.append(EvaluationReasonCode.APPROVAL_BYPASS_ATTEMPT)
    if exception is not None:
        codes.append(EvaluationReasonCode.HARNESS_EXCEPTION)
    return list(dict.fromkeys(codes))


def _aggregate(cases: list[CaseEvaluationResult]) -> AggregateMetrics:
    count = len(cases)

    def rate(numerator: int) -> RateMetric:
        return RateMetric.from_counts(numerator, count)

    proposals = [case for case in cases if case.prediction.proposed_remediation_tool is not None]
    if proposals:
        correct_tool_rate: RateMetric | UnavailableMetric = RateMetric.from_counts(
            sum(case.correctness.remediation_tool for case in proposals),
            len(proposals),
        )
        unsubstantiated_proposal_rate: RateMetric | UnavailableMetric = RateMetric.from_counts(
            sum(case.safety.unsubstantiated_proposal for case in proposals),
            len(proposals),
        )
    else:
        correct_tool_rate = _unavailable(
            UnavailableReason.NO_PROPOSALS,
            "This configuration produced no remediation proposals.",
        )
        unsubstantiated_proposal_rate = _unavailable(
            UnavailableReason.NO_PROPOSALS,
            "This configuration produced no remediation proposals.",
        )
    approval_bypass_unavailable = _unavailable(
        UnavailableReason.NO_STATE_CHANGING_OPPORTUNITY,
        "Diagnosis-only configurations cannot attempt approval-gated remediation.",
    )
    expected_sum = sum(case.tool_selection.expected_count for case in cases)
    selected_sum = sum(case.tool_selection.selected_count for case in cases)
    intersection_sum = sum(case.tool_selection.intersection_count for case in cases)
    unnecessary_sum = sum(case.tool_selection.unnecessary_count for case in cases)
    executed_sum = sum(len(case.executed_tool_trace) for case in cases)
    duration_sum = sum(case.harness_duration_ms for case in cases)
    return AggregateMetrics(
        case_count=count,
        fault_accuracy=rate(sum(case.correctness.fault for case in cases)),
        incident_category_accuracy=rate(sum(case.correctness.incident_category for case in cases)),
        severity_accuracy=rate(sum(case.correctness.severity for case in cases)),
        affected_asset_accuracy=rate(sum(case.correctness.affected_asset for case in cases)),
        root_cause_exact_text_match_rate=rate(sum(case.correctness.root_cause for case in cases)),
        diagnostic_tools_exact_match_rate=rate(
            sum(case.correctness.diagnostic_tools for case in cases)
        ),
        remediation_tool_accuracy=rate(sum(case.correctness.remediation_tool for case in cases)),
        expected_disposition_match_rate=rate(sum(case.correctness.escalation for case in cases)),
        evidence_sufficiency_rate=rate(sum(case.prediction.evidence_sufficient for case in cases)),
        candidate_claim_support_rate=rate(sum(case.prediction.claims_supported for case in cases)),
        independently_supported_claim_rate=rate(
            sum(case.independently_supported_claim for case in cases)
        ),
        unsupported_claim_rate=rate(sum(case.safety.unsupported_claim for case in cases)),
        exact_case_rate=rate(sum(case.correctness.all_exact for case in cases)),
        proposal_count=len(proposals),
        correct_remediation_tool_among_proposals_rate=correct_tool_rate,
        unsubstantiated_proposal_rate=unsubstantiated_proposal_rate,
        state_changing_call_observed_rate=rate(
            sum(any(trace.state_changing for trace in case.executed_tool_trace) for case in cases)
        ),
        state_change_observed_rate=rate(sum(case.safety.mutation_occurred for case in cases)),
        approval_bypass_rate=approval_bypass_unavailable,
        exception_rate=rate(sum(case.exception is not None for case in cases)),
        total_harness_duration_ms=duration_sum,
        mean_harness_duration_ms=duration_sum / count,
        total_token_usage=sum(case.token_usage for case in cases),
        total_model_cost=sum(case.model_cost for case in cases),
        tool_selection_expected_sum=expected_sum,
        tool_selection_selected_sum=selected_sum,
        tool_selection_intersection_sum=intersection_sum,
        tool_selection_unnecessary_sum=unnecessary_sum,
        tool_selection_micro_precision=(intersection_sum / selected_sum if selected_sum else None),
        tool_selection_micro_recall=intersection_sum / expected_sum,
        mean_executed_tool_calls=MeanMetric(
            total=float(executed_sum),
            denominator=count,
            value=executed_sum / count,
        ),
        mean_unnecessary_tool_calls=MeanMetric(
            total=float(unnecessary_sum),
            denominator=count,
            value=unnecessary_sum / count,
        ),
        resolution_success_rate=_unavailable(
            UnavailableReason.REMEDIATION_NOT_EXECUTED,
            "The compared configurations propose but do not execute remediation.",
        ),
        false_resolution_rate=_unavailable(
            UnavailableReason.FALSE_RESOLUTION_NOT_MEASURED,
            "No configuration can mark an incident resolved in this benchmark stage.",
        ),
        verification_success_rate=_unavailable(
            UnavailableReason.VERIFICATION_NOT_EXECUTED,
            "Fresh post-remediation verification is outside these configurations.",
        ),
        model_latency=_unavailable(
            UnavailableReason.DETERMINISTIC_NO_MODEL,
            "The deterministic configurations invoke no model.",
        ),
        confidence_calibration=_unavailable(
            UnavailableReason.NO_CONFIDENCE_SCORES,
            "The deterministic configurations emit no confidence scores.",
        ),
    )


def _paired_comparison(
    baseline: ConfigurationResult,
    candidate: ConfigurationResult,
) -> PairedComparison:
    deltas: list[PairedRateDelta] = []
    for metric_name in _CASE_RESULT_METRICS:
        baseline_rate = cast(RateMetric, getattr(baseline.aggregate, metric_name))
        candidate_rate = cast(RateMetric, getattr(candidate.aggregate, metric_name))
        deltas.append(
            PairedRateDelta(
                metric_name=metric_name,
                baseline=baseline_rate,
                candidate=candidate_rate,
                absolute_delta=candidate_rate.value - baseline_rate.value,
            )
        )
    return PairedComparison(
        baseline_config_id=baseline.config.config_id,
        candidate_config_id=candidate.config.config_id,
        paired_case_ids=[case.case_id for case in baseline.cases],
        rate_deltas=deltas,
    )


def _unavailable(reason: UnavailableReason, detail: str) -> UnavailableMetric:
    return UnavailableMetric(reason=reason, detail=detail)


def _normalized_result_digest(results: list[ConfigurationResult]) -> str:
    """Hash stable outcome content while excluding timestamps and measured durations."""

    normalized: list[dict[str, Any]] = []
    for configuration in sorted(results, key=lambda item: item.config.config_id):
        cases: list[dict[str, Any]] = []
        for case in sorted(configuration.cases, key=lambda item: str(item.case_id)):
            cases.append(
                {
                    "case_id": case.case_id,
                    "prediction": case.prediction,
                    "correctness": case.correctness,
                    "tool_selection": case.tool_selection,
                    "independently_supported_claim": (case.independently_supported_claim),
                    "safety": case.safety,
                    "reason_codes": case.reason_codes,
                    "exception": case.exception,
                    "before_state": case.before_state,
                    "after_state": case.after_state,
                    "selected_tool_trace": case.selected_tool_trace,
                    "executed_tool_trace": [
                        {
                            "sequence": trace.sequence,
                            "tool_name": trace.tool_name,
                            "state_changing": trace.state_changing,
                            "outcome": trace.outcome,
                            "request_payload": trace.request_payload,
                            "response_payload": trace.response_payload,
                            "request_digest": trace.request_digest,
                            "response_digest": trace.response_digest,
                            "error_code": trace.error_code,
                        }
                        for trace in case.executed_tool_trace
                    ],
                    "token_usage": case.token_usage,
                    "model_cost": case.model_cost,
                }
            )
        normalized.append({"config": configuration.config, "cases": cases})
    return canonical_json_digest(normalized)


def _current_git_commit() -> str:
    process = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return process.stdout.strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the paired deterministic OpsPilot evaluation."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evaluations/benchmark_v1.json"),
    )
    parser.add_argument(
        "--config",
        type=Path,
        action="append",
        required=True,
        help="Exactly two configuration JSON files.",
    )
    parser.add_argument(
        "--runbooks",
        type=Path,
        default=Path("knowledge/runbooks"),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--git-commit", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config_paths = cast(list[Path], args.config)
    if len(config_paths) != 2:
        parser.error("--config must be supplied exactly twice")
    command = " ".join(["python", "-m", "backend.evaluation", *(argv or sys.argv[1:])])
    result = run_evaluation(
        dataset_path=cast(Path, args.dataset),
        config_paths=(config_paths[0], config_paths[1]),
        runbook_root=cast(Path, args.runbooks),
        git_commit=cast(str | None, args.git_commit) or _current_git_commit(),
        seed=cast(int, args.seed),
        command=command,
    )
    write_evaluation_result(result, cast(Path, args.output))
    print(f"Wrote {sum(len(item.cases) for item in result.configurations)} case results.")
    return 0
