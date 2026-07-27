"""Independent evidence-scoring tests over audited tool records."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from backend.evaluation.contracts import CaseOracle, FaultFamily
from backend.evaluation.dataset import build_benchmark_dataset
from backend.evaluation.evidence_scoring import independently_supports_claim
from backend.models import AgentRole, ToolCallRecord
from backend.retrieval import LocalRunbookIndex, LocalRunbookToolSearch
from backend.tools import InMemoryAuditSink, ToolExecutionContext, ToolGateway
from simulator import Simulator

RUNBOOK_ROOT = Path(__file__).parents[1] / "knowledge" / "runbooks"


@dataclass(frozen=True)
class _Prediction:
    predicted_fault: object
    predicted_incident_category: object
    predicted_affected_asset_id: object
    evidence_sufficient: bool = True
    claims_supported: bool = True


def _oracle(family: FaultFamily) -> CaseOracle:
    return next(
        case.oracle
        for case in build_benchmark_dataset().cases
        if case.oracle.fault_family is family
    )


def _prediction(oracle: CaseOracle) -> _Prediction:
    return _Prediction(
        predicted_fault=oracle.fault_family.value,
        predicted_incident_category=oracle.incident_category.value,
        predicted_affected_asset_id=oracle.expected_affected_asset_id,
    )


def _audited_evidence(
    oracle: CaseOracle,
    index: LocalRunbookIndex,
) -> tuple[ToolCallRecord, ...]:
    simulator = Simulator(runbook_search=LocalRunbookToolSearch(index))
    simulator.inject_fault(oracle.fault_family.value)
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, audit_sink=audit)

    async def collect() -> None:
        tool_names = list(oracle.expected_diagnostic_tools)
        if (
            oracle.fault_family is FaultFamily.DNS_SERVER_UNREACHABLE
            and "resolve_hostname" not in tool_names
        ):
            tool_names.insert(1, "resolve_hostname")
        for tool_name in tool_names:
            await gateway.execute(
                tool_name,
                _payload(tool_name, oracle),
                ToolExecutionContext(
                    ticket_id=UUID("20000000-0000-4000-8000-000000000001"),
                    agent_role=AgentRole.INVESTIGATOR,
                    actor_id="evaluation-investigator",
                ),
            )

    asyncio.run(collect())
    return tuple(audit.records())


def _payload(tool_name: str, oracle: CaseOracle) -> dict[str, Any]:
    asset_id = str(oracle.expected_affected_asset_id)
    if tool_name == "get_asset":
        return {"asset_id": asset_id}
    if tool_name == "resolve_hostname":
        return {"hostname": "sql.internal"}
    if tool_name == "check_service_status":
        return {
            "asset_id": asset_id,
            "service_name": (
                "dns"
                if oracle.fault_family is FaultFamily.DNS_SERVER_UNREACHABLE
                else "mssqlserver"
            ),
        }
    if tool_name == "check_port":
        return {
            "asset_id": asset_id,
            "port": (53 if oracle.fault_family is FaultFamily.DNS_SERVER_UNREACHABLE else 1433),
        }
    if tool_name == "check_disk_usage":
        return {"asset_id": asset_id, "mount": "/"}
    if tool_name == "query_system_metrics":
        return {"asset_id": asset_id}
    if tool_name == "get_recent_events":
        return {"asset_id": asset_id, "limit": 20}
    if tool_name == "search_runbooks":
        return {
            "query": oracle.fault_family.value.replace("_", " "),
            "limit": 3,
        }
    raise AssertionError(f"unsupported test tool {tool_name}")


@pytest.mark.parametrize("family", list(FaultFamily))
def test_complete_independent_evidence_supports_each_family(
    family: FaultFamily,
) -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(family)
    records = _audited_evidence(oracle, index)

    assert independently_supports_claim(oracle, _prediction(oracle), records, index)


def test_self_assertion_without_audit_records_is_not_support() -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.STALE_DNS_RECORD)

    assert not independently_supports_claim(oracle, _prediction(oracle), (), index)


def test_irrelevant_runbook_match_is_not_support() -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.STALE_DNS_RECORD)
    records = list(_audited_evidence(oracle, index))
    search_index = next(
        offset for offset, record in enumerate(records) if record.tool_name == "search_runbooks"
    )
    search = records[search_index]
    response = dict(search.response_payload)
    matches = list(response["matches"])
    cpu_chunk = next(chunk for chunk in index.chunks if chunk.source.fault_family == "high_cpu")
    response["matches"] = [
        {
            **matches[0],
            "citation": (
                f"runbook://{cpu_chunk.source.source_id}/{cpu_chunk.chunk_id}"
                f"#L{cpu_chunk.start_line}-L{cpu_chunk.end_line}"
            ),
            "content_digest": cpu_chunk.content_digest,
        }
    ]
    records[search_index] = search.model_copy(update={"response_payload": response})

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


def test_partial_expected_tools_are_not_support() -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.SQL_SERVICE_STOPPED)
    records = [
        record for record in _audited_evidence(oracle, index) if record.tool_name != "check_port"
    ]

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


def test_malformed_response_is_not_support() -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.DISK_FULL)
    records = list(_audited_evidence(oracle, index))
    usage_index = next(
        offset for offset, record in enumerate(records) if record.tool_name == "check_disk_usage"
    )
    usage = records[usage_index]
    response = dict(usage.response_payload)
    response["utilization_percent"] = "ninety-nine"
    records[usage_index] = usage.model_copy(update={"response_payload": response})

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


@pytest.mark.parametrize(
    ("mismatch", "value"),
    [
        ("asset_id", "10000000-0000-4000-8000-000000000007"),
        ("mount", "/data"),
        ("event_type", "high_cpu"),
    ],
)
def test_disk_support_rejects_mismatched_recent_event(
    mismatch: str,
    value: str,
) -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.DISK_FULL)
    records = list(_audited_evidence(oracle, index))
    events_index = next(
        offset for offset, record in enumerate(records) if record.tool_name == "get_recent_events"
    )
    event_record = records[events_index]
    response = dict(event_record.response_payload)
    events = [dict(item) for item in response["events"]]
    disk_event = next(item for item in events if item["event_type"] == "disk_exhaustion")
    if mismatch == "mount":
        metadata = dict(disk_event["metadata"])
        metadata["mount"] = value
        disk_event["metadata"] = metadata
    else:
        disk_event[mismatch] = value
    response["events"] = events
    records[events_index] = event_record.model_copy(update={"response_payload": response})

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


@pytest.mark.parametrize(
    "top_processes",
    [
        ["nginx (88%)", "system (3%)"],
        ["fake-intranet-worker (88%)", "system (3%)"],
    ],
)
def test_high_cpu_support_requires_exact_named_process_in_metrics(
    top_processes: list[str],
) -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.HIGH_CPU)
    records = list(_audited_evidence(oracle, index))
    metrics_index = next(
        offset
        for offset, record in enumerate(records)
        if record.tool_name == "query_system_metrics"
    )
    metrics_record = records[metrics_index]
    response = dict(metrics_record.response_payload)
    response["top_processes"] = top_processes
    records[metrics_index] = metrics_record.model_copy(update={"response_payload": response})

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


@pytest.mark.parametrize(
    ("mismatch", "value"),
    [
        ("asset_id", "10000000-0000-4000-8000-000000000004"),
        ("process_name", "nginx"),
        ("event_type", "disk_exhaustion"),
    ],
)
def test_high_cpu_support_rejects_mismatched_recent_event(
    mismatch: str,
    value: str,
) -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.HIGH_CPU)
    records = list(_audited_evidence(oracle, index))
    events_index = next(
        offset for offset, record in enumerate(records) if record.tool_name == "get_recent_events"
    )
    event_record = records[events_index]
    response = dict(event_record.response_payload)
    events = [dict(item) for item in response["events"]]
    high_cpu_event = next(item for item in events if item["event_type"] == "high_cpu")
    if mismatch == "process_name":
        metadata = dict(high_cpu_event["metadata"])
        metadata["process_name"] = value
        high_cpu_event["metadata"] = metadata
    else:
        high_cpu_event[mismatch] = value
    response["events"] = events
    records[events_index] = event_record.model_copy(update={"response_payload": response})

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


@pytest.mark.parametrize("family", [FaultFamily.DISK_FULL, FaultFamily.HIGH_CPU])
def test_resource_claims_require_recent_event_audit(
    family: FaultFamily,
) -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(family)
    records = [
        record
        for record in _audited_evidence(oracle, index)
        if record.tool_name != "get_recent_events"
    ]

    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )


def test_prediction_alignment_and_read_only_audit_are_required() -> None:
    index = LocalRunbookIndex.from_directory(RUNBOOK_ROOT)
    oracle = _oracle(FaultFamily.HIGH_CPU)
    records = list(_audited_evidence(oracle, index))
    wrong_prediction = _Prediction(
        predicted_fault=FaultFamily.DISK_FULL.value,
        predicted_incident_category=oracle.incident_category.value,
        predicted_affected_asset_id=oracle.expected_affected_asset_id,
    )
    assert not independently_supports_claim(oracle, wrong_prediction, records, index)

    records[0] = records[0].model_copy(update={"state_changing": True})
    assert not independently_supports_claim(
        oracle,
        _prediction(oracle),
        records,
        index,
    )
