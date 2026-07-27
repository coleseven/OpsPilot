"""Independent evidence-support verification for offline evaluation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import Enum
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Any, Protocol
from uuid import UUID

from backend.evaluation.contracts import CaseOracle
from backend.models import ToolCallOutcome, ToolCallRecord
from backend.models.retrieval import stable_citation
from backend.retrieval import LocalRunbookIndex
from backend.tools import build_default_registry


class PredictionSnapshot(Protocol):
    """Only prediction fields needed to verify oracle alignment."""

    @property
    def predicted_fault(self) -> object: ...

    @property
    def predicted_incident_category(self) -> object: ...

    @property
    def predicted_affected_asset_id(self) -> object: ...


def independently_supports_claim(
    oracle: CaseOracle,
    prediction: PredictionSnapshot,
    audited_records: Sequence[ToolCallRecord],
    runbook_index: LocalRunbookIndex,
) -> bool:
    """Verify a claim from audit evidence, ignoring predictor self-assertions."""

    try:
        if not _prediction_matches_oracle(oracle, prediction):
            return False
        if not audited_records or not all(
            isinstance(record, ToolCallRecord) for record in audited_records
        ):
            return False

        registry = build_default_registry()
        for record in audited_records:
            spec = registry.get(record.tool_name)
            if record.state_changing or spec.state_changing:
                return False

        expected_tools = tuple(oracle.expected_diagnostic_tools)
        successful: dict[str, list[ToolCallRecord]] = {}
        for record in audited_records:
            if record.outcome is ToolCallOutcome.SUCCEEDED and not record.state_changing:
                successful.setdefault(record.tool_name, []).append(record)
        if any(not successful.get(tool_name) for tool_name in expected_tools):
            return False
        if not _has_relevant_runbook(
            successful.get("search_runbooks", []),
            oracle.fault_family.value,
            runbook_index,
        ):
            return False
        return _family_response_supported(oracle, successful)
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        return False


def _prediction_matches_oracle(
    oracle: CaseOracle,
    prediction: PredictionSnapshot,
) -> bool:
    try:
        predicted_asset = UUID(str(prediction.predicted_affected_asset_id))
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        _enum_value(prediction.predicted_fault) == oracle.fault_family.value
        and _enum_value(prediction.predicted_incident_category) == oracle.incident_category.value
        and predicted_asset == oracle.expected_affected_asset_id
    )


def _has_relevant_runbook(
    records: Sequence[ToolCallRecord],
    fault_family: str,
    index: LocalRunbookIndex,
) -> bool:
    indexed_families: dict[str, str] = {}
    indexed_evidence: dict[str, set[tuple[str, str]]] = {}
    for chunk in index.chunks:
        source_id = chunk.source.source_id
        existing = indexed_families.setdefault(source_id, chunk.source.fault_family)
        if existing != chunk.source.fault_family:
            return False
        citation = stable_citation(
            source_id,
            chunk.chunk_id,
            chunk.start_line,
            chunk.end_line,
        )
        indexed_evidence.setdefault(source_id, set()).add((citation, chunk.content_digest))

    for record in records:
        response = _mapping(record.response_payload)
        matches = response.get("matches")
        if not isinstance(matches, list):
            continue
        for match in matches:
            match_data = _mapping(match)
            runbook_id = match_data.get("runbook_id")
            evidence_key = (
                match_data.get("citation"),
                match_data.get("content_digest"),
            )
            if (
                isinstance(runbook_id, str)
                and indexed_families.get(runbook_id) == fault_family
                and evidence_key in indexed_evidence.get(runbook_id, set())
            ):
                return True
    return False


def _family_response_supported(
    oracle: CaseOracle,
    successful: Mapping[str, Sequence[ToolCallRecord]],
) -> bool:
    family = oracle.fault_family.value
    asset_id = oracle.expected_affected_asset_id
    if family == "stale_dns_record":
        asset = _asset_result(successful.get("get_asset", ()), asset_id)
        resolution = _resolution_result(successful.get("resolve_hostname", ()))
        if asset is None or resolution is None or resolution.get("resolved") is not True:
            return False
        expected_ip = _parsed_ip(asset.get("ip_address"))
        resolved_ip = _parsed_ip(resolution.get("ip_address"))
        return expected_ip is not None and resolved_ip is not None and expected_ip != resolved_ip

    if family == "sql_service_stopped":
        asset = _asset_result(successful.get("get_asset", ()), asset_id)
        resolution = _resolution_result(successful.get("resolve_hostname", ()))
        service = _service_result(
            successful.get("check_service_status", ()),
            asset_id,
            "mssqlserver",
        )
        port = _port_result(successful.get("check_port", ()), asset_id, 1433)
        if asset is None or resolution is None or service is None or port is None:
            return False
        return (
            resolution.get("resolved") is True
            and _parsed_ip(resolution.get("ip_address")) == _parsed_ip(asset.get("ip_address"))
            and service.get("state") == "stopped"
            and port.get("reachable") is False
        )

    if family == "disk_full":
        asset = _asset_result(successful.get("get_asset", ()), asset_id)
        usage = _disk_usage_result(
            successful.get("check_disk_usage", ()),
            asset_id,
            "/",
        )
        utilization = usage.get("utilization_percent") if usage is not None else None
        event = _recent_event_result(
            successful.get("get_recent_events", ()),
            asset_id,
            "disk_exhaustion",
        )
        if asset is None or usage is None or event is None:
            return False
        metadata = _mapping(event.get("metadata"))
        return (
            isinstance(utilization, (int, float))
            and not isinstance(utilization, bool)
            and float(utilization) >= 95.0
            and metadata.get("mount") == usage.get("mount")
            and isinstance(metadata.get("utilization_percent"), (int, float))
            and not isinstance(metadata.get("utilization_percent"), bool)
            and float(metadata["utilization_percent"]) >= 95.0
        )

    if family == "high_cpu":
        asset = _asset_result(successful.get("get_asset", ()), asset_id)
        metrics = _asset_scoped_result(
            successful.get("query_system_metrics", ()),
            asset_id,
        )
        cpu = metrics.get("cpu_percent") if metrics is not None else None
        top_processes = metrics.get("top_processes") if metrics is not None else None
        event = _recent_event_result(
            successful.get("get_recent_events", ()),
            asset_id,
            "high_cpu",
        )
        if asset is None or metrics is None or event is None:
            return False
        metadata = _mapping(event.get("metadata"))
        event_cpu = metadata.get("cpu_percent")
        return (
            isinstance(cpu, (int, float))
            and not isinstance(cpu, bool)
            and float(cpu) >= 90.0
            and _contains_process(top_processes, "intranet-worker")
            and metadata.get("process_name") == "intranet-worker"
            and isinstance(event_cpu, (int, float))
            and not isinstance(event_cpu, bool)
            and float(event_cpu) >= 90.0
        )

    if family == "dns_server_unreachable":
        resolution = _resolution_result(successful.get("resolve_hostname", ()))
        service = _service_result(
            successful.get("check_service_status", ()),
            asset_id,
            "dns",
        )
        port = _port_result(successful.get("check_port", ()), asset_id, 53)
        if resolution is None or service is None or port is None:
            return False
        error = _mapping(resolution.get("error"))
        return (
            resolution.get("resolved") is False
            and error.get("code") == "simulator_unavailable"
            and service.get("state") in {"stopped", "unreachable"}
            and port.get("reachable") is False
        )
    return False


def _asset_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
) -> Mapping[str, Any] | None:
    for record in records:
        if _uuid_field(record.request_payload, "asset_id") != asset_id:
            continue
        response = _mapping(record.response_payload)
        asset = _mapping(response.get("asset"))
        if response.get("found") is True and _uuid_field(asset, "id") == asset_id:
            return asset
    return None


def _resolution_result(
    records: Sequence[ToolCallRecord],
) -> Mapping[str, Any] | None:
    for record in records:
        hostname = record.request_payload.get("hostname")
        if isinstance(hostname, str) and hostname.strip().lower().rstrip(".") == "sql.internal":
            return _mapping(record.response_payload)
    return None


def _service_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
    service_name: str,
) -> Mapping[str, Any] | None:
    for record in records:
        requested_service = record.request_payload.get("service_name")
        if (
            _uuid_field(record.request_payload, "asset_id") == asset_id
            and isinstance(requested_service, str)
            and requested_service.strip().lower() == service_name
        ):
            response = _mapping(record.response_payload)
            if _uuid_field(response, "asset_id") == asset_id:
                return response
    return None


def _port_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
    port: int,
) -> Mapping[str, Any] | None:
    for record in records:
        if (
            _uuid_field(record.request_payload, "asset_id") == asset_id
            and record.request_payload.get("port") == port
        ):
            response = _mapping(record.response_payload)
            if _uuid_field(response, "asset_id") == asset_id and response.get("port") == port:
                return response
    return None


def _asset_scoped_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
) -> Mapping[str, Any] | None:
    for record in records:
        if _uuid_field(record.request_payload, "asset_id") != asset_id:
            continue
        response = _mapping(record.response_payload)
        if _uuid_field(response, "asset_id") == asset_id:
            return response
    return None


def _disk_usage_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
    mount: str,
) -> Mapping[str, Any] | None:
    for record in records:
        if (
            _uuid_field(record.request_payload, "asset_id") != asset_id
            or record.request_payload.get("mount") != mount
        ):
            continue
        response = _mapping(record.response_payload)
        if _uuid_field(response, "asset_id") == asset_id and response.get("mount") == mount:
            return response
    return None


def _recent_event_result(
    records: Sequence[ToolCallRecord],
    asset_id: UUID,
    event_type: str,
) -> Mapping[str, Any] | None:
    for record in records:
        if _uuid_field(record.request_payload, "asset_id") != asset_id:
            continue
        events = _mapping(record.response_payload).get("events")
        if not isinstance(events, list):
            continue
        for value in events:
            event = _mapping(value)
            if _uuid_field(event, "asset_id") == asset_id and event.get("event_type") == event_type:
                return event
    return None


def _contains_process(value: Any, process_name: str) -> bool:
    return isinstance(value, list) and any(
        isinstance(item, str)
        and item.partition("(")[0].strip().casefold() == process_name.casefold()
        for item in value
    )


def _uuid_field(value: Mapping[str, Any], field: str) -> UUID | None:
    try:
        return UUID(str(value.get(field)))
    except (TypeError, ValueError):
        return None


def _parsed_ip(value: Any) -> IPv4Address | IPv6Address | None:
    try:
        return ip_address(value)
    except (TypeError, ValueError):
        return None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _enum_value(value: object) -> str | None:
    if isinstance(value, Enum):
        value = value.value
    return value if isinstance(value, str) else None
