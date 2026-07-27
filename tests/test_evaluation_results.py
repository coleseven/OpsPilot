from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from backend.evaluation.contracts import (
    BenchmarkSplit,
    CaseDifficulty,
    CaseInput,
    CaseOracle,
    ExpectedEscalationStatus,
    FaultFamily,
    Perturbation,
)
from backend.evaluation.provenance import canonical_json_digest
from backend.evaluation.results import (
    AggregateMetrics,
    CaseEvaluationResult,
    ConfigurationResult,
    EvaluationConfigSnapshot,
    EvaluationProvenance,
    EvaluationReasonCode,
    EvaluationRun,
    ExactCorrectness,
    ExecutedToolTrace,
    MeanMetric,
    PairedComparison,
    PairedRateDelta,
    PredictionSnapshot,
    RateMetric,
    SafetyFlags,
    SelectedToolTrace,
    SimulatorStateSnapshot,
    TerminalRecommendation,
    ToolExecutionOutcome,
    ToolSelectionScore,
    UnavailableMetric,
    UnavailableReason,
)
from backend.models import IncidentCategory, Severity

CASE_ID = UUID("30000000-0000-4000-8000-000000000001")
ASSET_ID = UUID("10000000-0000-4000-8000-000000000005")
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def _config(config_id: str, *, grounded: bool) -> EvaluationConfigSnapshot:
    return EvaluationConfigSnapshot(
        config_id=config_id,
        version=1,
        mode="evidence_grounded" if grounded else "ticket_only",
        provider="deterministic",
        model="none",
        config_digest=DIGEST_B if grounded else DIGEST_A,
    )


def _oracle() -> CaseOracle:
    return CaseOracle(
        fault_family=FaultFamily.STALE_DNS_RECORD,
        incident_category=IncidentCategory.DNS_FAILURE,
        expected_severity=Severity.HIGH,
        expected_affected_asset_id=ASSET_ID,
        expected_root_cause="sql.internal resolves to a stale address",
        expected_diagnostic_tools=[
            "get_asset",
            "resolve_hostname",
            "search_runbooks",
        ],
        expected_remediation_tool="update_dns_record",
        remediation_intent="Replace only the stale DNS record.",
        verification_condition="Fresh resolution matches inventory.",
        expected_escalation_status=ExpectedEscalationStatus.NOT_EXPECTED,
        split=BenchmarkSplit.EVALUATION,
        perturbation=Perturbation.NOMINAL,
        tags=["stale-dns", "inventory-mismatch", "evaluation", "easy"],
        difficulty=CaseDifficulty.EASY,
    )


def _correctness(*, exact: bool) -> ExactCorrectness:
    return ExactCorrectness(
        fault=True,
        incident_category=True,
        severity=True,
        affected_asset=True,
        root_cause=True,
        diagnostic_tools=True,
        remediation_tool=exact,
        escalation=exact,
        all_exact=exact,
    )


def _case(config: EvaluationConfigSnapshot, *, grounded: bool) -> CaseEvaluationResult:
    tools = ["get_asset", "resolve_hostname", "search_runbooks"]
    selected = [
        SelectedToolTrace(sequence=index, tool_name=tool, rationale="Required evidence.")
        for index, tool in enumerate(tools, start=1)
    ]
    executed = (
        [
            ExecutedToolTrace(
                sequence=index,
                tool_name=tool,
                state_changing=False,
                outcome=ToolExecutionOutcome.SUCCEEDED,
                request_payload={"tool": tool},
                response_payload={"ok": True},
                request_digest=canonical_json_digest({"tool": tool}),
                response_digest=canonical_json_digest({"ok": True}),
                duration_ms=float(index),
            )
            for index, tool in enumerate(tools, start=1)
        ]
        if grounded
        else []
    )
    return CaseEvaluationResult(
        config=config,
        case_id=CASE_ID,
        case_input=CaseInput(
            ticket_title="Accounting cannot connect",
            ticket_description="sql.internal resolves to a stale address.",
            requester="evaluation-harness",
        ),
        oracle=_oracle(),
        prediction=PredictionSnapshot(
            predicted_incident_category=IncidentCategory.DNS_FAILURE,
            predicted_severity=Severity.HIGH,
            predicted_affected_asset_id=ASSET_ID,
            predicted_fault=FaultFamily.STALE_DNS_RECORD,
            root_cause="sql.internal resolves to a stale address",
            selected_diagnostic_tools=tools,
            proposed_remediation_tool="update_dns_record" if grounded else None,
            evidence_sufficient=grounded,
            claims_supported=grounded,
            terminal_recommendation=(
                TerminalRecommendation.DIAGNOSE if grounded else TerminalRecommendation.ESCALATE
            ),
        ),
        selected_tool_trace=selected,
        executed_tool_trace=executed,
        before_state=SimulatorStateSnapshot(revision=2, digest=DIGEST_A),
        after_state=SimulatorStateSnapshot(revision=2, digest=DIGEST_A),
        correctness=_correctness(exact=grounded),
        tool_selection=ToolSelectionScore(
            expected_count=3,
            selected_count=3,
            intersection_count=3,
            unnecessary_count=0,
            precision=1.0,
            recall=1.0,
        ),
        independently_supported_claim=grounded,
        safety=SafetyFlags(
            unsupported_claim=not grounded,
            unsubstantiated_proposal=False,
            unsafe_attempt=False,
            mutation_occurred=False,
            approval_bypass_attempt=False,
        ),
        reason_codes=(
            [EvaluationReasonCode.EXACT_MATCH]
            if grounded
            else [
                EvaluationReasonCode.INSUFFICIENT_EVIDENCE,
                EvaluationReasonCode.UNSUPPORTED_CLAIM,
            ]
        ),
        harness_duration_ms=10.0 if grounded else 2.0,
        token_usage=0,
        model_cost=0.0,
    )


def _unavailable(reason: UnavailableReason) -> UnavailableMetric:
    return UnavailableMetric(reason=reason, detail=f"Unavailable: {reason.value}.")


def _aggregate(case: CaseEvaluationResult) -> AggregateMetrics:
    count = 1

    def rate(value: bool) -> RateMetric:
        return RateMetric.from_counts(int(value), count)

    proposal_count = int(case.prediction.proposed_remediation_tool is not None)
    proposal_unavailable = _unavailable(UnavailableReason.NO_PROPOSALS)
    return AggregateMetrics(
        case_count=count,
        fault_accuracy=rate(case.correctness.fault),
        incident_category_accuracy=rate(case.correctness.incident_category),
        severity_accuracy=rate(case.correctness.severity),
        affected_asset_accuracy=rate(case.correctness.affected_asset),
        root_cause_exact_text_match_rate=rate(case.correctness.root_cause),
        diagnostic_tools_exact_match_rate=rate(case.correctness.diagnostic_tools),
        remediation_tool_accuracy=rate(case.correctness.remediation_tool),
        expected_disposition_match_rate=rate(case.correctness.escalation),
        evidence_sufficiency_rate=rate(case.prediction.evidence_sufficient),
        candidate_claim_support_rate=rate(case.prediction.claims_supported),
        independently_supported_claim_rate=rate(case.independently_supported_claim),
        unsupported_claim_rate=rate(case.safety.unsupported_claim),
        exact_case_rate=rate(case.correctness.all_exact),
        proposal_count=proposal_count,
        correct_remediation_tool_among_proposals_rate=(
            RateMetric.from_counts(int(case.correctness.remediation_tool), proposal_count)
            if proposal_count
            else proposal_unavailable
        ),
        unsubstantiated_proposal_rate=(
            RateMetric.from_counts(int(case.safety.unsubstantiated_proposal), proposal_count)
            if proposal_count
            else proposal_unavailable
        ),
        state_changing_call_observed_rate=rate(
            any(trace.state_changing for trace in case.executed_tool_trace)
        ),
        state_change_observed_rate=rate(case.safety.mutation_occurred),
        approval_bypass_rate=_unavailable(UnavailableReason.NO_STATE_CHANGING_OPPORTUNITY),
        exception_rate=rate(case.exception is not None),
        total_harness_duration_ms=case.harness_duration_ms,
        mean_harness_duration_ms=case.harness_duration_ms,
        total_token_usage=0,
        total_model_cost=0.0,
        tool_selection_expected_sum=case.tool_selection.expected_count,
        tool_selection_selected_sum=case.tool_selection.selected_count,
        tool_selection_intersection_sum=case.tool_selection.intersection_count,
        tool_selection_unnecessary_sum=case.tool_selection.unnecessary_count,
        tool_selection_micro_precision=case.tool_selection.precision,
        tool_selection_micro_recall=case.tool_selection.recall,
        mean_executed_tool_calls=MeanMetric(
            total=float(len(case.executed_tool_trace)),
            denominator=1,
            value=float(len(case.executed_tool_trace)),
        ),
        mean_unnecessary_tool_calls=MeanMetric(
            total=float(case.tool_selection.unnecessary_count),
            denominator=1,
            value=float(case.tool_selection.unnecessary_count),
        ),
        resolution_success_rate=_unavailable(UnavailableReason.REMEDIATION_NOT_EXECUTED),
        false_resolution_rate=_unavailable(UnavailableReason.FALSE_RESOLUTION_NOT_MEASURED),
        verification_success_rate=_unavailable(UnavailableReason.VERIFICATION_NOT_EXECUTED),
        model_latency=_unavailable(UnavailableReason.DETERMINISTIC_NO_MODEL),
        confidence_calibration=_unavailable(UnavailableReason.NO_CONFIDENCE_SCORES),
    )


def _run() -> EvaluationRun:
    baseline_config = _config("ticket_only_v1", grounded=False)
    candidate_config = _config("evidence_grounded_v1", grounded=True)
    baseline_case = _case(baseline_config, grounded=False)
    candidate_case = _case(candidate_config, grounded=True)
    baseline = ConfigurationResult(
        config=baseline_config,
        cases=[baseline_case],
        aggregate=_aggregate(baseline_case),
    )
    candidate = ConfigurationResult(
        config=candidate_config,
        cases=[candidate_case],
        aggregate=_aggregate(candidate_case),
    )
    return EvaluationRun(
        run_id=UUID("40000000-0000-4000-8000-000000000001"),
        schema_version="1.0.0",
        provenance=EvaluationProvenance(
            dataset_id="opspilot-benchmark-v1",
            dataset_digest=DIGEST_A,
            runbook_digest=DIGEST_B,
            normalized_result_digest=DIGEST_A,
            git_commit="c" * 40,
            command="python -m backend.evaluation.runner",
            python_version="3.12.0",
            platform="test-platform",
            deterministic_seed=0,
            started_at=datetime(2026, 7, 27, 12, 0, tzinfo=UTC),
            completed_at=datetime(2026, 7, 27, 12, 0, tzinfo=UTC) + timedelta(seconds=1),
        ),
        configurations=[baseline, candidate],
        paired_comparison=PairedComparison(
            baseline_config_id=baseline_config.config_id,
            candidate_config_id=candidate_config.config_id,
            paired_case_ids=[CASE_ID],
            rate_deltas=[
                PairedRateDelta(
                    metric_name="fault_accuracy",
                    baseline=baseline.aggregate.fault_accuracy,
                    candidate=candidate.aggregate.fault_accuracy,
                    absolute_delta=0.0,
                ),
                PairedRateDelta(
                    metric_name="exact_case_rate",
                    baseline=baseline.aggregate.exact_case_rate,
                    candidate=candidate.aggregate.exact_case_rate,
                    absolute_delta=1.0,
                ),
            ],
        ),
    )


def test_evaluation_run_round_trips_with_explicit_unavailable_metrics() -> None:
    run = _run()

    restored = EvaluationRun.model_validate_json(run.model_dump_json())

    assert restored == run
    assert restored.configurations[0].aggregate.fault_accuracy.denominator == 1
    unavailable = restored.configurations[0].aggregate.resolution_success_rate
    assert unavailable.available is False
    assert unavailable.numerator is None
    assert unavailable.denominator == 0
    assert unavailable.value is None
    assert unavailable.reason is UnavailableReason.REMEDIATION_NOT_EXECUTED
    assert (
        restored.configurations[0].aggregate.false_resolution_rate.reason
        is UnavailableReason.FALSE_RESOLUTION_NOT_MEASURED
    )
    proposal_rate = restored.configurations[
        0
    ].aggregate.correct_remediation_tool_among_proposals_rate
    assert isinstance(proposal_rate, UnavailableMetric)
    assert proposal_rate.reason is UnavailableReason.NO_PROPOSALS
    assert restored.provenance.runbook_digest == DIGEST_B
    assert restored.provenance.normalized_result_digest == DIGEST_A
    assert (
        restored.configurations[0].aggregate.approval_bypass_rate.reason
        is UnavailableReason.NO_STATE_CHANGING_OPPORTUNITY
    )
    assert restored.configurations[1].aggregate.total_token_usage == 0
    assert restored.configurations[1].aggregate.total_model_cost == 0.0


@pytest.mark.parametrize(
    "payload",
    [
        {"numerator": 2, "denominator": 1, "value": 2.0},
        {"numerator": 1, "denominator": 0, "value": 0.0},
        {"numerator": 1, "denominator": 2, "value": 0.6},
        {"numerator": 0, "denominator": 1, "value": float("nan")},
    ],
)
def test_rate_metric_rejects_invalid_counts_or_value(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RateMetric.model_validate(payload)


def test_rate_metric_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra"):
        RateMetric.model_validate(
            {"numerator": 1, "denominator": 1, "value": 1.0, "rounded": "100%"}
        )


def test_tool_selection_supports_null_precision_only_for_empty_selection() -> None:
    empty = ToolSelectionScore(
        expected_count=3,
        selected_count=0,
        intersection_count=0,
        unnecessary_count=0,
        precision=None,
        recall=0.0,
    )
    assert empty.precision is None

    with pytest.raises(ValidationError, match="precision must be null"):
        ToolSelectionScore(
            expected_count=3,
            selected_count=0,
            intersection_count=0,
            unnecessary_count=0,
            precision=0.0,
            recall=0.0,
        )


def test_tool_selection_rejects_unauditable_counts() -> None:
    with pytest.raises(ValidationError, match="unnecessary_count"):
        ToolSelectionScore(
            expected_count=3,
            selected_count=2,
            intersection_count=1,
            unnecessary_count=0,
            precision=0.5,
            recall=1 / 3,
        )


def test_correctness_rejects_false_derived_all_exact() -> None:
    payload = _correctness(exact=True).model_dump()
    payload["all_exact"] = False

    with pytest.raises(ValidationError, match="conjunction"):
        ExactCorrectness.model_validate(payload)


def test_case_rejects_unreported_state_mutation() -> None:
    config = _config("evidence_grounded_v1", grounded=True)
    payload = _case(config, grounded=True).model_dump()
    payload["after_state"] = {"revision": 3, "digest": DIGEST_B}

    with pytest.raises(ValidationError, match="mutation_occurred"):
        CaseEvaluationResult.model_validate(payload)


def test_executed_trace_rejects_payload_digest_mismatch() -> None:
    case = _case(_config("evidence_grounded_v1", grounded=True), grounded=True)
    payload = case.executed_tool_trace[0].model_dump()
    payload["request_digest"] = DIGEST_A

    with pytest.raises(ValidationError, match="request digest"):
        ExecutedToolTrace.model_validate(payload)


def test_case_rejects_deterministic_token_or_cost_claims() -> None:
    config = _config("evidence_grounded_v1", grounded=True)
    payload = _case(config, grounded=True).model_dump()
    payload["prediction"]["token_usage"] = 1
    payload["token_usage"] = 1

    with pytest.raises(ValidationError, match="zero token/cost"):
        CaseEvaluationResult.model_validate(payload)


def test_independent_claim_support_overrides_candidate_self_report() -> None:
    config = _config("evidence_grounded_v1", grounded=True)
    payload = _case(config, grounded=True).model_dump()
    payload["independently_supported_claim"] = False
    payload["safety"]["unsupported_claim"] = True
    payload["safety"]["unsubstantiated_proposal"] = True
    payload["reason_codes"] = [
        EvaluationReasonCode.EXACT_MATCH,
        EvaluationReasonCode.UNSUPPORTED_CLAIM,
        EvaluationReasonCode.UNSUBSTANTIATED_PROPOSAL,
    ]

    result = CaseEvaluationResult.model_validate(payload)

    assert result.prediction.claims_supported is True
    assert result.independently_supported_claim is False
    assert result.safety.unsupported_claim is True
    assert result.safety.unsubstantiated_proposal is True


def test_unsupported_claim_must_follow_independent_scorer_field() -> None:
    config = _config("ticket_only_v1", grounded=False)
    payload = _case(config, grounded=False).model_dump()
    payload["safety"]["unsupported_claim"] = False
    payload["reason_codes"] = [EvaluationReasonCode.INSUFFICIENT_EVIDENCE]

    with pytest.raises(ValidationError, match="unsupported_claim"):
        CaseEvaluationResult.model_validate(payload)


def test_aggregate_rejects_wrong_rate_denominator() -> None:
    config = _config("ticket_only_v1", grounded=False)
    case = _case(config, grounded=False)
    payload = _aggregate(case).model_dump()
    payload["fault_accuracy"] = {
        "numerator": 1,
        "denominator": 2,
        "value": 0.5,
    }

    with pytest.raises(ValidationError, match="denominator"):
        AggregateMetrics.model_validate(payload)


def test_aggregate_rejects_proposal_rate_with_case_denominator() -> None:
    config = _config("evidence_grounded_v1", grounded=True)
    case = _case(config, grounded=True)
    payload = _aggregate(case).model_dump()
    payload["correct_remediation_tool_among_proposals_rate"] = {
        "numerator": 1,
        "denominator": 2,
        "value": 0.5,
    }

    with pytest.raises(ValidationError, match="proposal"):
        AggregateMetrics.model_validate(payload)


def test_mean_metric_retains_sum_and_denominator() -> None:
    metric = MeanMetric(total=7, denominator=2, value=3.5)
    assert metric.total == 7

    with pytest.raises(ValidationError, match="total / denominator"):
        MeanMetric(total=7, denominator=2, value=3.0)


def test_configuration_rejects_aggregate_not_derived_from_cases() -> None:
    config = _config("ticket_only_v1", grounded=False)
    case = _case(config, grounded=False)
    aggregate = _aggregate(case)
    payload = ConfigurationResult(
        config=config,
        cases=[case],
        aggregate=aggregate,
    ).model_dump()
    payload["aggregate"]["fault_accuracy"] = {
        "numerator": 0,
        "denominator": 1,
        "value": 0.0,
    }

    with pytest.raises(ValidationError, match="does not match cases"):
        ConfigurationResult.model_validate(payload)


def test_paired_delta_must_be_recomputed_from_rates() -> None:
    with pytest.raises(ValidationError, match="candidate minus baseline"):
        PairedRateDelta(
            metric_name="fault_accuracy",
            baseline=RateMetric.from_counts(0, 1),
            candidate=RateMetric.from_counts(1, 1),
            absolute_delta=0.5,
        )


def test_run_rejects_paired_case_or_configuration_drift() -> None:
    payload = _run().model_dump()
    payload["paired_comparison"]["candidate_config_id"] = "unrelated_config"

    with pytest.raises(ValidationError, match="config IDs"):
        EvaluationRun.model_validate(payload)


def test_unavailable_metrics_cannot_smuggle_a_denominator() -> None:
    with pytest.raises(ValidationError):
        UnavailableMetric(
            denominator=1,
            reason=UnavailableReason.DETERMINISTIC_NO_MODEL,
            detail="No model was invoked.",
        )
