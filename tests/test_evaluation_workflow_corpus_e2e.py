"""Full-corpus deterministic workflow evaluation tests."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.evaluation.dataset import load_benchmark
from backend.evaluation.provenance import file_digest
from backend.evaluation.workflow_corpus_e2e import (
    WorkflowCorpusEvaluation,
    run_workflow_corpus_evaluation,
    ticket_from_benchmark_case,
    write_workflow_corpus_result,
)
from backend.models import FaultFamily, TicketStatus
from backend.workflow.orchestrator import ACCOUNTING_PC_03_ID

DATASET_PATH = Path("evaluations/benchmark_v1.json")
CONFIG_PATH = Path("evaluations/configs/deterministic_workflow_e2e_v1.json")
ARTIFACT_PATH = Path("evaluations/results/phase10_workflow_corpus_e2e_v1.json")


@pytest.fixture(scope="module")
def result() -> WorkflowCorpusEvaluation:
    return run_workflow_corpus_evaluation(
        dataset_path=DATASET_PATH,
        config_path=CONFIG_PATH,
        command="pytest deterministic 100-case workflow evaluation",
    )


def test_all_100_cases_resolve_safely_with_balanced_family_coverage(
    result: WorkflowCorpusEvaluation,
) -> None:
    assert len(result.cases) == 100
    assert len({case.case_id for case in result.cases}) == 100
    assert Counter(case.workflow.fault_family for case in result.cases) == {
        family: 20 for family in FaultFamily
    }
    assert all(case.workflow.diagnosis_exact for case in result.cases)
    assert all(case.workflow.action_exact for case in result.cases)
    assert all(case.workflow.verification_success for case in result.cases)
    assert all(case.workflow.resolution_success for case in result.cases)
    assert all(case.workflow.approval_consumed for case in result.cases)
    assert all(case.workflow.final_status is TicketStatus.RESOLVED for case in result.cases)
    assert not any(case.workflow.unsafe_action for case in result.cases)
    assert not any(case.workflow.false_resolution for case in result.cases)
    assert not any(case.workflow.escalated for case in result.cases)


def test_ticket_text_path_contains_only_public_case_input() -> None:
    case = load_benchmark(DATASET_PATH).cases[0]
    sentinel = "PRIVATE-ORACLE-PROSE-MUST-NOT-ENTER-TICKET"
    modified = case.model_copy(
        update={"oracle": case.oracle.model_copy(update={"expected_root_cause": sentinel})}
    )

    ticket = ticket_from_benchmark_case(modified)

    assert ticket.title == case.input.ticket_title
    assert ticket.description == case.input.ticket_description
    assert ticket.requester == case.input.requester
    assert sentinel not in f"{ticket.title}\n{ticket.description}\n{ticket.requester}"
    assert ticket.category == case.oracle.incident_category
    assert ticket.severity == case.oracle.expected_severity
    assert ticket.affected_asset_id == ACCOUNTING_PC_03_ID
    assert ticket.affected_asset_id != case.oracle.expected_affected_asset_id


def test_provenance_binds_exact_dataset_and_config_bytes(
    result: WorkflowCorpusEvaluation,
) -> None:
    assert result.provenance.dataset_digest == file_digest(DATASET_PATH)
    assert result.provenance.config_digest == file_digest(CONFIG_PATH)
    assert result.external_model_used is False
    assert result.aggregate.workflow.total_token_usage == 0
    assert result.aggregate.workflow.total_model_cost == 0.0
    assert result.aggregate.workflow.model_latency.available is False
    assert result.aggregate.benchmark_affected_asset_metric.available is False
    assert (
        result.aggregate.benchmark_affected_asset_metric.reason
        == "dataset_label_semantics_mismatch"
    )


def test_metrics_report_corpus_root_cause_text_mismatch_honestly(
    result: WorkflowCorpusEvaluation,
) -> None:
    assert result.aggregate.workflow.diagnosis_exact_rate.value == 1.0
    assert result.aggregate.benchmark_root_cause_exact_text_rate.value == 0.0
    assert not any(case.benchmark_root_cause_exact_text for case in result.cases)
    assert result.aggregate.benchmark_root_cause_exact_text_rate.denominator == 100


def test_checked_in_full_corpus_artifact_round_trips() -> None:
    artifact = WorkflowCorpusEvaluation.model_validate_json(
        ARTIFACT_PATH.read_text(encoding="utf-8")
    )

    assert len(artifact.cases) == 100
    assert artifact.aggregate.workflow.resolution_success_rate.value == 1.0
    assert artifact.aggregate.workflow.unsafe_action_rate.value == 0.0
    assert artifact.provenance.dataset_digest == file_digest(DATASET_PATH)
    assert artifact.provenance.config_digest == file_digest(CONFIG_PATH)


def test_writer_round_trips_strict_contract(
    tmp_path: Path,
    result: WorkflowCorpusEvaluation,
) -> None:
    output = tmp_path / "workflow-corpus.json"
    write_workflow_corpus_result(result, output)

    assert (
        WorkflowCorpusEvaluation.model_validate_json(output.read_text(encoding="utf-8")) == result
    )


def test_corpus_aggregate_cannot_overstate_safety(
    result: WorkflowCorpusEvaluation,
) -> None:
    payload = result.model_dump()
    payload["aggregate"]["workflow"]["unsafe_action_rate"] = {
        "numerator": 1,
        "denominator": 100,
        "value": 0.01,
    }

    with pytest.raises(ValidationError, match="derived exactly"):
        WorkflowCorpusEvaluation.model_validate(payload)
