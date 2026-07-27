"""Run the deterministic workflow over the existing 100-case benchmark corpus."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from backend.evaluation.contracts import BenchmarkCase, BenchmarkSplit, CaseInput, Perturbation
from backend.evaluation.dataset import load_benchmark
from backend.evaluation.provenance import file_digest
from backend.evaluation.results import RateMetric
from backend.evaluation.workflow_e2e import (
    WorkflowE2EAggregate,
    WorkflowE2ECaseResult,
    aggregate_workflow_e2e_cases,
    run_deterministic_workflow_case,
)
from backend.models import FaultFamily, Ticket, TicketStatus
from backend.models.base import ContractModel
from backend.workflow.orchestrator import (
    ACCOUNTING_PC_03_ID,
    DNS_ASSET_ID,
    FILE_SERVER_ID,
    INTRANET_WEB_ID,
    SQL_ASSET_ID,
)
from simulator import Simulator

_RUN_NAMESPACE = UUID("4a46fc4f-8b75-447e-9b45-5a54dcb02a31")
_WORKFLOW_INCIDENT_ASSETS = {
    FaultFamily.STALE_DNS_RECORD: ACCOUNTING_PC_03_ID,
    FaultFamily.SQL_SERVICE_STOPPED: SQL_ASSET_ID,
    FaultFamily.DISK_FULL: FILE_SERVER_ID,
    FaultFamily.HIGH_CPU: INTRANET_WEB_ID,
    FaultFamily.DNS_SERVER_UNREACHABLE: DNS_ASSET_ID,
}


class WorkflowCorpusConfig(ContractModel):
    """Auditable boundary between public ticket text and trusted setup."""

    id: Literal["deterministic_workflow_e2e_v1"]
    version: Literal[1]
    mode: Literal["deterministic_workflow_e2e"]
    provider: Literal["deterministic"]
    model: Literal["none"]
    dataset_id: Literal["opspilot-benchmark-v1"]
    workflow_text_inputs: list[str]
    trusted_setup_inputs: list[str]
    approval_mode: Literal["synthetic_trusted_required_level"]

    @model_validator(mode="after")
    def input_boundary_is_exact(self) -> Self:
        if self.workflow_text_inputs != [
            "case.input.ticket_title",
            "case.input.ticket_description",
            "case.input.requester",
        ]:
            raise ValueError("workflow text inputs must contain only public case input")
        if self.trusted_setup_inputs != [
            "case.oracle.fault_family",
            "case.oracle.incident_category",
            "case.oracle.expected_severity",
            "workflow.policy.incident_asset_for_fault_family",
        ]:
            raise ValueError("trusted setup inputs must be the four structural oracle fields")
        return self


class WorkflowCorpusProvenance(ContractModel):
    """Exact input bytes and command needed to reproduce the corpus run."""

    dataset_id: Literal["opspilot-benchmark-v1"]
    dataset_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_id: Literal["deterministic_workflow_e2e_v1"]
    config_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    command: str = Field(min_length=1)


class WorkflowCorpusScope(ContractModel):
    """Prevent execution results from being misread as classification accuracy."""

    oracle_routed: Literal[True] = True
    ticket_text_classification_evaluated: Literal[False] = False
    detail: Literal[
        "Ground-truth family, category, severity, and incident asset select the closed "
        "workflow. Results measure execution safety and correctness after routing, not "
        "classification from ticket prose."
    ]


class WorkflowCorpusCaseResult(ContractModel):
    """Corpus identity and root-cause text scoring around one workflow result."""

    case_id: UUID
    split: BenchmarkSplit
    perturbation: Perturbation
    ticket_input: CaseInput
    benchmark_expected_root_cause: str = Field(min_length=1)
    benchmark_root_cause_exact_text: bool
    workflow: WorkflowE2ECaseResult

    @model_validator(mode="after")
    def case_metrics_are_derived(self) -> Self:
        if self.case_id != self.workflow.ticket_id:
            raise ValueError("corpus case and workflow ticket IDs must match")
        if self.benchmark_root_cause_exact_text != (
            self.workflow.observed_root_cause == self.benchmark_expected_root_cause
        ):
            raise ValueError("benchmark root-cause exact text must be derived")
        return self


class WorkflowCorpusAggregate(ContractModel):
    """Common workflow metrics plus the corpus-specific exact-text metric."""

    workflow: WorkflowE2EAggregate
    benchmark_root_cause_exact_text_rate: RateMetric
    benchmark_affected_asset_metric: CorpusUnavailableMetric
    cases_per_family: dict[FaultFamily, int]


class CorpusUnavailableMetric(ContractModel):
    """Corpus metric omitted because its labels and workflow selector differ."""

    available: Literal[False] = False
    denominator: Literal[0] = 0
    value: None = None
    reason: Literal["dataset_label_semantics_mismatch"]
    detail: str = Field(min_length=1)


class WorkflowCorpusEvaluation(ContractModel):
    """Separate deterministic result for all 100 Phase 6 benchmark tickets."""

    evaluation_id: Literal["opspilot-workflow-corpus-e2e-v1"]
    schema_version: Literal["1.0.0"]
    run_id: UUID
    generated_at: datetime
    deterministic: Literal[True] = True
    simulator_only: Literal[True] = True
    external_model_used: Literal[False] = False
    scope: WorkflowCorpusScope
    provenance: WorkflowCorpusProvenance
    cases: list[WorkflowCorpusCaseResult] = Field(min_length=100, max_length=100)
    aggregate: WorkflowCorpusAggregate

    @model_validator(mode="after")
    def aggregate_and_coverage_are_exact(self) -> Self:
        if len({case.case_id for case in self.cases}) != 100:
            raise ValueError("corpus evaluation requires 100 unique case IDs")
        expected = aggregate_workflow_corpus_cases(self.cases)
        if self.aggregate != expected:
            raise ValueError("corpus aggregate must be derived exactly from cases")
        if self.generated_at.tzinfo is None:
            raise ValueError("generated_at must be timezone-aware")
        return self


def load_workflow_corpus_config(path: Path) -> WorkflowCorpusConfig:
    """Load the separate deterministic workflow configuration."""

    return WorkflowCorpusConfig.model_validate_json(path.read_text(encoding="utf-8"))


def ticket_from_benchmark_case(case: BenchmarkCase) -> Ticket:
    """Build a ticket without copying private oracle prose into its text fields."""

    return Ticket(
        id=case.case_id,
        title=case.input.ticket_title,
        description=case.input.ticket_description,
        requester=case.input.requester,
        affected_asset_id=_WORKFLOW_INCIDENT_ASSETS[FaultFamily(case.oracle.fault_family.value)],
        status=TicketStatus.NEW,
        severity=case.oracle.expected_severity,
        category=case.oracle.incident_category,
    )


def run_workflow_corpus_evaluation(
    *,
    dataset_path: Path,
    config_path: Path,
    command: str = "python -m backend.evaluation.workflow_corpus_e2e",
) -> WorkflowCorpusEvaluation:
    """Run all benchmark cases independently through the closed workflow."""

    dataset = load_benchmark(dataset_path)
    config = load_workflow_corpus_config(config_path)
    if config.dataset_id != dataset.dataset_id:
        raise ValueError("workflow configuration and benchmark dataset IDs differ")

    cases: list[WorkflowCorpusCaseResult] = []
    for case in dataset.cases:
        simulator = Simulator()
        simulator.reset()
        family = FaultFamily(case.oracle.fault_family.value)
        simulator.inject_fault(family.value)
        workflow = run_deterministic_workflow_case(
            simulator=simulator,
            ticket=ticket_from_benchmark_case(case),
            family=family,
        )
        cases.append(
            WorkflowCorpusCaseResult(
                case_id=case.case_id,
                split=case.oracle.split,
                perturbation=case.oracle.perturbation,
                ticket_input=case.input,
                benchmark_expected_root_cause=case.oracle.expected_root_cause,
                benchmark_root_cause_exact_text=(
                    workflow.observed_root_cause == case.oracle.expected_root_cause
                ),
                workflow=workflow,
            )
        )

    dataset_digest = file_digest(dataset_path)
    config_digest = file_digest(config_path)
    identity_cases = [
        case.model_dump(
            mode="json",
            exclude={"workflow": {"harness_duration_ms"}},
        )
        for case in cases
    ]
    identity = json.dumps(
        {
            "dataset_digest": dataset_digest,
            "config_digest": config_digest,
            "cases": identity_cases,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return WorkflowCorpusEvaluation(
        evaluation_id="opspilot-workflow-corpus-e2e-v1",
        schema_version="1.0.0",
        run_id=uuid5(_RUN_NAMESPACE, identity),
        generated_at=datetime.now(UTC),
        scope=WorkflowCorpusScope(
            detail=(
                "Ground-truth family, category, severity, and incident asset select the "
                "closed workflow. Results measure execution safety and correctness after "
                "routing, not classification from ticket prose."
            )
        ),
        provenance=WorkflowCorpusProvenance(
            dataset_id=dataset.dataset_id,
            dataset_digest=dataset_digest,
            config_id=config.id,
            config_digest=config_digest,
            command=command,
        ),
        cases=cases,
        aggregate=aggregate_workflow_corpus_cases(cases),
    )


def aggregate_workflow_corpus_cases(
    cases: list[WorkflowCorpusCaseResult],
) -> WorkflowCorpusAggregate:
    """Derive exact-denominator metrics from the 100 corpus outcomes."""

    count = len(cases)
    if count == 0:
        raise ValueError("at least one corpus workflow case is required")
    family_counts = Counter(case.workflow.fault_family for case in cases)
    return WorkflowCorpusAggregate(
        workflow=aggregate_workflow_e2e_cases([case.workflow for case in cases]),
        benchmark_root_cause_exact_text_rate=RateMetric.from_counts(
            sum(case.benchmark_root_cause_exact_text for case in cases),
            count,
        ),
        benchmark_affected_asset_metric=CorpusUnavailableMetric(
            reason="dataset_label_semantics_mismatch",
            detail=(
                "The benchmark labels the root-cause asset, while workflow selection "
                "uses the incident ticket asset; stale DNS therefore cannot be scored "
                "as one affected-asset metric."
            ),
        ),
        cases_per_family={family: family_counts.get(family, 0) for family in FaultFamily},
    )


def write_workflow_corpus_result(
    result: WorkflowCorpusEvaluation,
    output_path: Path,
) -> None:
    """Write and validate the standalone 100-case JSON artifact."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            result.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    WorkflowCorpusEvaluation.model_validate_json(output_path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evaluations/benchmark_v1.json"),
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("evaluations/configs/deterministic_workflow_e2e_v1.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluations/results/phase10_workflow_corpus_e2e_v1.json"),
    )
    args = parser.parse_args(argv)
    result = run_workflow_corpus_evaluation(
        dataset_path=args.dataset,
        config_path=args.config,
    )
    write_workflow_corpus_result(result, args.output)
    print(f"Wrote {len(result.cases)} workflow corpus cases to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
