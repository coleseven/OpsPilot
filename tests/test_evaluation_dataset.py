"""Contract and invariant tests for the deterministic benchmark corpus."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.evaluation.contracts import (
    BenchmarkCase,
    BenchmarkSplit,
    CaseInput,
    FaultFamily,
    Perturbation,
)
from backend.evaluation.dataset import (
    BENCHMARK_CASE_COUNT,
    CASES_PER_FAMILY,
    BenchmarkValidationError,
    build_benchmark_dataset,
    load_benchmark,
    validate_benchmark,
)
from backend.models import IncidentCategory
from simulator import FAULT_SCENARIOS
from simulator.core import ASSET_IDS

BENCHMARK_PATH = Path(__file__).parents[1] / "evaluations" / "benchmark_v1.json"


def test_checked_in_benchmark_matches_canonical_builder() -> None:
    loaded = load_benchmark(BENCHMARK_PATH)
    generated = build_benchmark_dataset()

    assert loaded == generated
    assert len(loaded.cases) == BENCHMARK_CASE_COUNT
    assert [case.case_id for case in loaded.cases] == [case.case_id for case in generated.cases]


def test_dataset_is_balanced_across_families_strata_and_splits() -> None:
    dataset = load_benchmark(BENCHMARK_PATH)
    counts = Counter(case.oracle.fault_family.value for case in dataset.cases)

    assert set(counts) == set(FAULT_SCENARIOS)
    assert set(counts) == {family.value for family in FaultFamily}
    assert counts == {family: CASES_PER_FAMILY for family in FAULT_SCENARIOS}
    assert len({case.case_id for case in dataset.cases}) == BENCHMARK_CASE_COUNT
    for family in FaultFamily:
        cases = [case for case in dataset.cases if case.oracle.fault_family is family]
        assert Counter(case.oracle.perturbation for case in cases) == {
            Perturbation.NOMINAL: 8,
            Perturbation.AMBIGUOUS: 6,
            Perturbation.MISLEADING: 6,
        }
        assert Counter(case.oracle.split for case in cases) == {
            BenchmarkSplit.DEVELOPMENT: 4,
            BenchmarkSplit.EVALUATION: 16,
        }


def test_ground_truth_is_complete_and_diagnostics_are_read_only() -> None:
    dataset = load_benchmark(BENCHMARK_PATH)

    assert all(case.oracle.expected_root_cause for case in dataset.cases)
    assert all(
        case.oracle.expected_affected_asset_id in ASSET_IDS.values() for case in dataset.cases
    )
    assert all(case.oracle.expected_diagnostic_tools for case in dataset.cases)
    assert all(case.oracle.expected_remediation_tool for case in dataset.cases)
    assert all(case.oracle.remediation_intent for case in dataset.cases)
    assert all(case.oracle.verification_condition for case in dataset.cases)
    assert all(len(case.oracle.tags) >= 4 for case in dataset.cases)


def test_each_family_has_distinct_noncanonical_wording_strata() -> None:
    dataset = load_benchmark(BENCHMARK_PATH)

    for family in FaultFamily:
        cases = [case for case in dataset.cases if case.oracle.fault_family is family]
        titles_by_stratum = {
            perturbation: {
                case.input.ticket_title
                for case in cases
                if case.oracle.perturbation is perturbation
            }
            for perturbation in Perturbation
        }
        assert all(len(titles) == 1 for titles in titles_by_stratum.values())
        assert len(set().union(*titles_by_stratum.values())) == 3

        descriptions_by_stratum = {
            perturbation: {
                case.input.ticket_description
                for case in cases
                if case.oracle.perturbation is perturbation
            }
            for perturbation in Perturbation
        }
        assert descriptions_by_stratum[Perturbation.NOMINAL].isdisjoint(
            descriptions_by_stratum[Perturbation.AMBIGUOUS]
        )
        assert descriptions_by_stratum[Perturbation.NOMINAL].isdisjoint(
            descriptions_by_stratum[Perturbation.MISLEADING]
        )

    labels = {family.value for family in FaultFamily}
    for case in dataset.cases:
        visible_text = f"{case.input.ticket_title} {case.input.ticket_description}".lower()
        assert all(label not in visible_text for label in labels)


def test_candidate_input_rejects_id_and_ground_truth_leakage() -> None:
    raw = build_benchmark_dataset().cases[0].input.model_dump(mode="json")

    for forbidden_field, value in (
        ("case_id", "4d1bf7be-4592-47a3-a8e4-8b884ea8db10"),
        ("fault_family", "stale_dns_record"),
        ("incident_category", "dns_failure"),
        ("severity", "high"),
        ("expected_severity", "high"),
        ("expected_affected_asset_id", str(ASSET_IDS["SQL-SERVER-01"])),
        ("expected_root_cause", "stale record"),
        ("expected_diagnostic_tools", ["resolve_hostname"]),
        ("expected_remediation_tool", "update_dns_record"),
        ("remediation_intent", "change a DNS record"),
    ):
        leaked = {**raw, forbidden_field: value}
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            CaseInput.model_validate(leaked)


def test_public_case_contract_rejects_unknown_fields() -> None:
    raw = build_benchmark_dataset().cases[0].model_dump(mode="json")
    raw["prediction"] = "stale_dns_record"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        BenchmarkCase.model_validate(raw)


def test_loader_rejects_ground_truth_inside_candidate_input(tmp_path: Path) -> None:
    raw = build_benchmark_dataset().model_dump(mode="json")
    raw["cases"][0]["input"]["fault_family"] = "stale_dns_record"
    path = tmp_path / "leaked-input.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(BenchmarkValidationError, match="Extra inputs are not permitted"):
        load_benchmark(path)


def test_loader_rejects_duplicate_case_ids(tmp_path: Path) -> None:
    raw = build_benchmark_dataset().model_dump(mode="json")
    raw["cases"][1]["case_id"] = raw["cases"][0]["case_id"]
    path = tmp_path / "duplicates.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(BenchmarkValidationError, match="IDs must be unique"):
        load_benchmark(path)


def test_validator_rejects_unbalanced_family_distribution() -> None:
    dataset = build_benchmark_dataset()
    case = dataset.cases[0]
    changed_oracle = case.oracle.model_copy(
        update={
            "fault_family": FaultFamily.HIGH_CPU,
            "incident_category": IncidentCategory.HIGH_RESOURCE_USAGE,
        }
    )
    dataset.cases[0] = case.model_copy(update={"oracle": changed_oracle})

    with pytest.raises(BenchmarkValidationError, match="20 cases per fault family"):
        validate_benchmark(dataset)


def test_validator_rejects_state_changing_diagnostic_tool() -> None:
    dataset = build_benchmark_dataset()
    case = dataset.cases[0]
    changed_oracle = case.oracle.model_copy(
        update={"expected_diagnostic_tools": ["get_asset", "update_dns_record"]}
    )
    dataset.cases[0] = case.model_copy(update={"oracle": changed_oracle})

    with pytest.raises(BenchmarkValidationError, match="state-changing diagnostic"):
        validate_benchmark(dataset)


def test_validator_rejects_affected_asset_outside_simulator_inventory() -> None:
    dataset = build_benchmark_dataset()
    case = dataset.cases[0]
    changed_oracle = case.oracle.model_copy(
        update={"expected_affected_asset_id": "ffffffff-ffff-4fff-8fff-ffffffffffff"}
    )
    dataset.cases[0] = case.model_copy(update={"oracle": changed_oracle})

    with pytest.raises(BenchmarkValidationError, match="affected asset inconsistent"):
        validate_benchmark(dataset)
