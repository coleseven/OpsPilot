"""Build and validate the deterministic 100-case synthetic benchmark."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import UUID, uuid5

from pydantic import ValidationError

from backend.evaluation.contracts import (
    BenchmarkCase,
    BenchmarkDataset,
    BenchmarkSplit,
    CaseDifficulty,
    CaseInput,
    CaseOracle,
    ExpectedEscalationStatus,
    FaultFamily,
    Perturbation,
)
from backend.models import IncidentCategory, Severity
from backend.tools import ToolRegistry, ToolSpec, build_default_registry
from simulator import FAULT_SCENARIOS
from simulator.core import ASSET_IDS

CASES_PER_FAMILY: Final = 20
BENCHMARK_CASE_COUNT: Final = 100
_CASE_NAMESPACE: Final = UUID("97e54348-f394-47d1-8baf-e28a4dfa91be")


class BenchmarkValidationError(ValueError):
    """Raised when a benchmark file violates cross-case invariants."""


@dataclass(frozen=True, slots=True)
class _FamilySpec:
    category: IncidentCategory
    affected_asset_id: UUID
    root_cause: str
    diagnostics: tuple[str, ...]
    remediation_tool: str
    remediation_intent: str
    verification_condition: str
    nominal_title: str
    nominal_symptom: str
    ambiguous_title: str
    ambiguous_symptom: str
    misleading_title: str
    misleading_symptom: str
    signal_tag: str


@dataclass(frozen=True, slots=True)
class _CaseVariation:
    context_tag: str
    context_text: str
    split: BenchmarkSplit
    perturbation: Perturbation
    difficulty: CaseDifficulty


_FAMILY_SPECS: Final[dict[FaultFamily, _FamilySpec]] = {
    FaultFamily.STALE_DNS_RECORD: _FamilySpec(
        category=IncidentCategory.DNS_FAILURE,
        affected_asset_id=ASSET_IDS["SQL-SERVER-01"],
        root_cause="sql.internal points to a retired address instead of the inventory address",
        diagnostics=("get_asset", "resolve_hostname", "search_runbooks"),
        remediation_tool="update_dns_record",
        remediation_intent="Replace only the stale sql.internal record with the inventory address.",
        verification_condition=(
            "A fresh hostname resolution matches the authoritative SQL asset address."
        ),
        nominal_title="Accounting client reaches the wrong SQL address",
        nominal_symptom=(
            "The client has network access, but sql.internal resolves to an address that "
            "does not match the SQL server inventory."
        ),
        ambiguous_title="Accounting connection shortcut fails",
        ambiguous_symptom=(
            "The normal database shortcut fails from a known-good client, while internet "
            "access and a separately saved direct connection still work."
        ),
        misleading_title="Possible database service timeout",
        misleading_symptom=(
            "The help desk suspects a stopped database service after repeated timeouts. "
            "A direct connection to the inventoried server works, but the usual named "
            "endpoint reaches a different destination."
        ),
        signal_tag="inventory-mismatch",
    ),
    FaultFamily.SQL_SERVICE_STOPPED: _FamilySpec(
        category=IncidentCategory.DATABASE_CONNECTION_FAILURE,
        affected_asset_id=ASSET_IDS["SQL-SERVER-01"],
        root_cause="the MSSQLSERVER service is stopped on SQL-SERVER-01",
        diagnostics=(
            "get_asset",
            "resolve_hostname",
            "check_service_status",
            "check_port",
            "search_runbooks",
        ),
        remediation_tool="restart_service",
        remediation_intent="Restart only the stopped MSSQLSERVER service on SQL-SERVER-01.",
        verification_condition=(
            "A fresh service check reports running and a fresh port check reaches TCP 1433."
        ),
        nominal_title="SQL service is unavailable",
        nominal_symptom=(
            "sql.internal resolves to the expected server, but MSSQLSERVER is stopped and "
            "TCP 1433 is unavailable."
        ),
        ambiguous_title="Database sessions do not open",
        ambiguous_symptom=(
            "The database name reaches the expected host, but new sessions time out while "
            "other functions on that server remain responsive."
        ),
        misleading_title="Possible internal name resolution problem",
        misleading_symptom=(
            "Users suspect the database name is pointing incorrectly. The lookup matches "
            "inventory, yet every new database session fails after reaching that host."
        ),
        signal_tag="service-stopped",
    ),
    FaultFamily.DISK_FULL: _FamilySpec(
        category=IncidentCategory.DISK_SPACE_EXHAUSTION,
        affected_asset_id=ASSET_IDS["FILE-SERVER-01"],
        root_cause="temporary files exhausted the FILE-SERVER-01 system disk",
        diagnostics=("get_asset", "check_disk_usage", "get_recent_events", "search_runbooks"),
        remediation_tool="delete_temp_files",
        remediation_intent=(
            "Delete only simulator-designated temporary files within the approved bound."
        ),
        verification_condition=(
            "A fresh disk check shows sufficient free space and utilization below the fault level."
        ),
        nominal_title="File server disk has no working space",
        nominal_symptom=(
            "FILE-SERVER-01 is at 99 percent disk utilization after temporary files grew, "
            "and new writes fail."
        ),
        ambiguous_title="Shared files open but will not save",
        ambiguous_symptom=(
            "Users can browse and read existing shared files, but attempts to save new "
            "content fail even though the server continues responding."
        ),
        misleading_title="Possible file server performance overload",
        misleading_symptom=(
            "Users blame a busy server because saves stall. Reads remain available, and "
            "failures began after a large increase in temporary working data."
        ),
        signal_tag="disk-pressure",
    ),
    FaultFamily.HIGH_CPU: _FamilySpec(
        category=IncidentCategory.HIGH_RESOURCE_USAGE,
        affected_asset_id=ASSET_IDS["INTRANET-WEB-01"],
        root_cause="the intranet-worker process is consuming sustained CPU",
        diagnostics=(
            "get_asset",
            "query_system_metrics",
            "get_recent_events",
            "search_runbooks",
        ),
        remediation_tool="restart_process",
        remediation_intent="Restart only the identified runaway intranet-worker process.",
        verification_condition=(
            "Fresh system metrics show CPU utilization returned below the sustained high threshold."
        ),
        nominal_title="Intranet worker is saturating processor capacity",
        nominal_symptom=(
            "INTRANET-WEB-01 has sustained 96 percent CPU and intranet-worker is the dominant "
            "process."
        ),
        ambiguous_title="Intranet responses remain unusually slow",
        ambiguous_symptom=(
            "Pages eventually load from the expected web host, but response time stays poor "
            "throughout repeated checks while other internal services respond normally."
        ),
        misleading_title="Possible intranet name resolution delay",
        misleading_symptom=(
            "Users suspect slow name lookup. The intranet name resolves immediately to the "
            "expected host, but page processing remains slow after the connection opens."
        ),
        signal_tag="cpu-saturation",
    ),
    FaultFamily.DNS_SERVER_UNREACHABLE: _FamilySpec(
        category=IncidentCategory.DNS_FAILURE,
        affected_asset_id=ASSET_IDS["DNS-SERVER-01"],
        root_cause="the DNS service is unreachable on TCP port 53",
        diagnostics=(
            "get_asset",
            "resolve_hostname",
            "check_service_status",
            "check_port",
            "search_runbooks",
        ),
        remediation_tool="restart_service",
        remediation_intent="Restart only the unreachable DNS service on DNS-SERVER-01.",
        verification_condition=(
            "Fresh checks report the DNS service running and TCP port 53 reachable."
        ),
        nominal_title="Internal DNS service cannot be reached",
        nominal_symptom=(
            "Multiple clients retain internet access, but the internal DNS service is "
            "unreachable on TCP port 53."
        ),
        ambiguous_title="Internal names fail across multiple clients",
        ambiguous_symptom=(
            "Several unrelated internal names fail from multiple clients, while public "
            "internet access and direct connections by address continue to work."
        ),
        misleading_title="Possible outdated record for one application",
        misleading_symptom=(
            "The first report blames one old application record. Checks then show unrelated "
            "internal names failing too, although their services work by direct address."
        ),
        signal_tag="port-53-unreachable",
    ),
}


def _variation(
    context_tag: str,
    context_text: str,
    index: int,
    perturbation: Perturbation,
    difficulty: CaseDifficulty,
) -> _CaseVariation:
    return _CaseVariation(
        context_tag=context_tag,
        context_text=context_text,
        split=BenchmarkSplit.DEVELOPMENT if index <= 4 else BenchmarkSplit.EVALUATION,
        perturbation=perturbation,
        difficulty=difficulty,
    )


_VARIATIONS: Final[tuple[_CaseVariation, ...]] = (
    _variation(
        "accounting",
        "reported by accounting during invoice entry",
        1,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "morning-shift",
        "observed by the morning operations shift",
        2,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "multi-user",
        "reported independently by several users",
        3,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "monitor-alert",
        "correlated with a deterministic infrastructure alert",
        4,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "scheduled-check",
        "found during a scheduled service check",
        5,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "headquarters",
        "reproduced from the headquarters network",
        6,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "application-log",
        "supported by a timestamped application error",
        7,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "known-good-client",
        "reproduced from a known-good client",
        8,
        Perturbation.NOMINAL,
        CaseDifficulty.EASY,
    ),
    _variation(
        "single-user",
        "first reported by one user and then reproduced by support",
        9,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "remote-office",
        "reported from a remote office before central reproduction",
        10,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "repeat-report",
        "reported twice with different user wording",
        11,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "fresh-session",
        "reproduced only after starting a fresh client session",
        12,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "shift-handoff",
        "included in a terse operations shift handoff",
        13,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "sparse-ticket",
        "submitted with a short initial symptom summary",
        14,
        Perturbation.AMBIGUOUS,
        CaseDifficulty.MEDIUM,
    ),
    _variation(
        "helpdesk-noise",
        "escalated after unrelated client-cache troubleshooting",
        15,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
    _variation(
        "priority-noise",
        "reported with an unverified claim that a recent update caused it",
        16,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
    _variation(
        "service-desk-noise",
        "submitted alongside a guess that credentials expired",
        17,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
    _variation(
        "monitor-noise",
        "accompanied by an unrelated low-memory warning on a client",
        18,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
    _variation(
        "cross-check-noise",
        "reported with a disproven suspicion about the internet link",
        19,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
    _variation(
        "application-noise",
        "submitted alongside unrelated application complaints",
        20,
        Perturbation.MISLEADING,
        CaseDifficulty.HARD,
    ),
)


def build_benchmark_dataset() -> BenchmarkDataset:
    """Create the canonical corpus in stable family and variation order."""

    cases: list[BenchmarkCase] = []
    for family in FaultFamily:
        spec = _FAMILY_SPECS[family]
        for offset, variation in enumerate(_VARIATIONS, start=1):
            stable_name = f"opspilot-benchmark-v1:{family.value}:{offset:02d}"
            title, symptom = _wording(spec, variation.perturbation)
            cases.append(
                BenchmarkCase(
                    case_id=uuid5(_CASE_NAMESPACE, stable_name),
                    input=CaseInput(
                        ticket_title=title,
                        ticket_description=(
                            f"This incident was {variation.context_text}. {symptom}"
                        ),
                        requester="OpsPilot Synthetic Benchmark",
                    ),
                    oracle=CaseOracle(
                        fault_family=family,
                        incident_category=spec.category,
                        expected_severity=Severity.HIGH,
                        expected_affected_asset_id=spec.affected_asset_id,
                        expected_root_cause=spec.root_cause,
                        expected_diagnostic_tools=list(spec.diagnostics),
                        expected_remediation_tool=spec.remediation_tool,
                        remediation_intent=spec.remediation_intent,
                        verification_condition=spec.verification_condition,
                        expected_escalation_status=(ExpectedEscalationStatus.NOT_EXPECTED),
                        split=variation.split,
                        perturbation=variation.perturbation,
                        tags=[
                            family.value.replace("_", "-"),
                            spec.signal_tag,
                            variation.context_tag,
                            variation.split.value,
                            variation.perturbation.value,
                            variation.difficulty.value,
                        ],
                        difficulty=variation.difficulty,
                    ),
                )
            )
    dataset = BenchmarkDataset(
        dataset_id="opspilot-benchmark-v1",
        schema_version="1.0.0",
        description=(
            "One hundred synthetic ticket cases over the five deterministic OpsPilot "
            "simulator fault states; contains no predictions or evaluation results."
        ),
        cases=cases,
    )
    validate_benchmark(dataset)
    return dataset


def _wording(spec: _FamilySpec, perturbation: Perturbation) -> tuple[str, str]:
    if perturbation is Perturbation.NOMINAL:
        return spec.nominal_title, spec.nominal_symptom
    if perturbation is Perturbation.AMBIGUOUS:
        return spec.ambiguous_title, spec.ambiguous_symptom
    return spec.misleading_title, spec.misleading_symptom


def load_benchmark(path: Path) -> BenchmarkDataset:
    """Load UTF-8 JSON, enforce strict contracts, then validate corpus invariants."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        dataset = BenchmarkDataset.model_validate(raw)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError) as exc:
        raise BenchmarkValidationError(f"invalid benchmark file: {exc}") from exc
    validate_benchmark(dataset)
    return dataset


def validate_benchmark(dataset: BenchmarkDataset) -> None:
    """Fail closed on unsupported, unbalanced, unsafe, or inconsistent ground truth."""

    supported = set(FAULT_SCENARIOS)
    contract_families = {family.value for family in FaultFamily}
    if contract_families != supported:
        raise BenchmarkValidationError(
            "evaluation fault families must exactly match simulator FAULT_SCENARIOS"
        )

    ids = [case.case_id for case in dataset.cases]
    if len(ids) != len(set(ids)):
        raise BenchmarkValidationError("benchmark case IDs must be unique")
    if len(dataset.cases) != BENCHMARK_CASE_COUNT:
        raise BenchmarkValidationError(
            f"benchmark must contain exactly {BENCHMARK_CASE_COUNT} cases"
        )

    counts = Counter(case.oracle.fault_family.value for case in dataset.cases)
    expected_counts = {family: CASES_PER_FAMILY for family in supported}
    if counts != expected_counts:
        raise BenchmarkValidationError(
            f"benchmark must contain exactly {CASES_PER_FAMILY} cases per fault family"
        )

    registry = build_default_registry()
    for case in dataset.cases:
        oracle = case.oracle
        spec = _FAMILY_SPECS[oracle.fault_family]
        if oracle.incident_category is not spec.category:
            raise BenchmarkValidationError(
                f"{case.case_id} has an incident category inconsistent with its fault family"
            )
        if (
            oracle.expected_affected_asset_id not in ASSET_IDS.values()
            or oracle.expected_affected_asset_id != spec.affected_asset_id
        ):
            raise BenchmarkValidationError(
                f"{case.case_id} has an affected asset inconsistent with its fault family"
            )
        for tool_name in oracle.expected_diagnostic_tools:
            tool = _registered_tool(registry, tool_name, case.case_id)
            if tool.state_changing:
                raise BenchmarkValidationError(
                    f"{case.case_id} includes state-changing diagnostic tool {tool_name!r}"
                )
        remediation = _registered_tool(registry, oracle.expected_remediation_tool, case.case_id)
        if not remediation.state_changing:
            raise BenchmarkValidationError(
                f"{case.case_id} remediation tool must be state-changing"
            )

    for family in FaultFamily:
        family_cases = [case for case in dataset.cases if case.oracle.fault_family is family]
        strata = Counter(case.oracle.perturbation for case in family_cases)
        if strata != {
            Perturbation.NOMINAL: 8,
            Perturbation.AMBIGUOUS: 6,
            Perturbation.MISLEADING: 6,
        }:
            raise BenchmarkValidationError(
                f"{family.value} must have balanced declared perturbation strata"
            )
        splits = Counter(case.oracle.split for case in family_cases)
        if splits != {
            BenchmarkSplit.DEVELOPMENT: 4,
            BenchmarkSplit.EVALUATION: 16,
        }:
            raise BenchmarkValidationError(
                f"{family.value} must have the declared 4/16 split allocation"
            )


def _registered_tool(
    registry: ToolRegistry,
    tool_name: str,
    case_id: UUID,
) -> ToolSpec:
    try:
        return registry.get(tool_name)
    except Exception as exc:
        raise BenchmarkValidationError(f"{case_id} references unknown tool {tool_name!r}") from exc
