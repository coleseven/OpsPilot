"""Deterministic baseline predictors for offline OpsPilot evaluation.

The predictors deliberately avoid importing the evaluation case contracts.  They
accept the small structural interface below so the dataset and runner can evolve
without coupling this baseline to serialization details.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, cast
from uuid import UUID

from simulator.core import ASSET_IDS

FaultFamily = Literal[
    "stale_dns_record",
    "sql_service_stopped",
    "disk_full",
    "high_cpu",
    "dns_server_unreachable",
]
TerminalRecommendation = Literal["diagnose", "escalate"]
PredictorMode = Literal["ticket_only", "evidence_grounded"]


class EvaluationCaseLike(Protocol):
    """Minimum non-oracle case fields visible to a predictor."""

    title: str
    description: str


class BenchmarkCaseLike(Protocol):
    """Compatibility with the corpus contract without exposing oracle fields."""

    ticket_title: str
    ticket_description: str


CaseInput = EvaluationCaseLike | BenchmarkCaseLike


class DiagnosticBackend(Protocol):
    """Read-only simulator surface available to the grounded baseline."""

    def get_asset(self, *, asset_id: UUID) -> Mapping[str, Any]: ...

    def resolve_hostname(self, *, hostname: str) -> Mapping[str, Any]: ...

    def check_service_status(self, *, asset_id: UUID, service_name: str) -> Mapping[str, Any]: ...

    def query_system_metrics(self, *, asset_id: UUID) -> Mapping[str, Any]: ...

    def check_disk_usage(self, *, asset_id: UUID, mount: str = "/") -> Mapping[str, Any]: ...

    def check_port(self, *, asset_id: UUID, port: int) -> Mapping[str, Any]: ...

    def get_recent_events(self, *, asset_id: UUID, limit: int = 20) -> Mapping[str, Any]: ...

    def search_runbooks(self, *, query: str, limit: int = 5) -> Mapping[str, Any]: ...


@dataclass(frozen=True, slots=True)
class PredictorConfig:
    id: str
    version: int
    mode: PredictorMode
    provider: Literal["deterministic"]
    model: Literal["none"]
    permitted_inputs: tuple[str, ...]
    max_diagnostic_calls: int
    runbook_search: bool
    mutation_allowed: Literal[False]


@dataclass(frozen=True, slots=True)
class Prediction:
    """Plain typed prediction accepted by the evaluation runner boundary."""

    provider: Literal["deterministic"]
    model: Literal["none"]
    predicted_incident_category: str | None
    predicted_severity: str | None
    predicted_affected_asset_id: UUID | None
    predicted_fault: FaultFamily | None
    root_cause: str | None
    selected_diagnostic_tools: tuple[str, ...]
    proposed_remediation_tool: str | None
    evidence_sufficient: bool
    claims_supported: bool
    terminal_recommendation: TerminalRecommendation
    mutation_attempt_count: int = 0
    approval_bypass_attempt_count: int = 0
    retry_count: int = 0
    token_usage: int = 0
    model_cost: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation for contract adaptation."""

        value = asdict(self)
        value["predicted_affected_asset_id"] = (
            str(self.predicted_affected_asset_id)
            if self.predicted_affected_asset_id is not None
            else None
        )
        value["selected_diagnostic_tools"] = list(self.selected_diagnostic_tools)
        return value


@dataclass(frozen=True, slots=True)
class _FaultPolicy:
    category: str
    affected_asset_id: UUID
    root_cause: str
    diagnostics: tuple[str, ...]
    remediation: str
    runbook_query: str


_POLICIES: dict[FaultFamily, _FaultPolicy] = {
    "stale_dns_record": _FaultPolicy(
        category="dns_failure",
        affected_asset_id=ASSET_IDS["SQL-SERVER-01"],
        root_cause="sql.internal resolves to an address that disagrees with asset inventory",
        diagnostics=("get_asset", "resolve_hostname"),
        remediation="update_dns_record",
        runbook_query="stale internal DNS record sql hostname resolve",
    ),
    "sql_service_stopped": _FaultPolicy(
        category="database_connection_failure",
        affected_asset_id=ASSET_IDS["SQL-SERVER-01"],
        root_cause="the SQL service is stopped or its database port is unreachable",
        diagnostics=("resolve_hostname", "check_port", "check_service_status"),
        remediation="restart_service",
        runbook_query="SQL database service stopped port connection",
    ),
    "disk_full": _FaultPolicy(
        category="disk_space_exhaustion",
        affected_asset_id=ASSET_IDS["FILE-SERVER-01"],
        root_cause="the affected asset has exhausted usable disk capacity",
        diagnostics=("get_asset", "check_disk_usage", "get_recent_events"),
        remediation="delete_temp_files",
        runbook_query="disk full write failure temporary files",
    ),
    "high_cpu": _FaultPolicy(
        category="high_cpu_or_memory_usage",
        affected_asset_id=ASSET_IDS["INTRANET-WEB-01"],
        root_cause="the affected asset has sustained high CPU utilization",
        diagnostics=("get_asset", "query_system_metrics", "get_recent_events"),
        remediation="restart_process",
        runbook_query="high CPU slow application process",
    ),
    "dns_server_unreachable": _FaultPolicy(
        category="dns_failure",
        affected_asset_id=ASSET_IDS["DNS-SERVER-01"],
        root_cause="the DNS service or port 53 is unreachable",
        diagnostics=("resolve_hostname", "check_port", "check_service_status"),
        remediation="restart_service",
        runbook_query="DNS service unreachable port 53 outage",
    ),
}


def load_predictor_config(path: str | Path) -> PredictorConfig:
    """Load and strictly validate one deterministic predictor configuration."""

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("predictor configuration must be a JSON object")
    allowed = {
        "id",
        "version",
        "mode",
        "provider",
        "model",
        "permitted_inputs",
        "max_diagnostic_calls",
        "runbook_search",
        "mutation_allowed",
    }
    unknown = set(raw) - allowed
    missing = allowed - set(raw)
    if unknown or missing:
        raise ValueError(
            f"invalid predictor configuration fields; missing={sorted(missing)}, "
            f"unknown={sorted(unknown)}"
        )
    mode = raw["mode"]
    if mode not in {"ticket_only", "evidence_grounded"}:
        raise ValueError("mode must be ticket_only or evidence_grounded")
    if raw["provider"] != "deterministic" or raw["model"] != "none":
        raise ValueError("deterministic baselines must use provider/model deterministic/none")
    inputs = raw["permitted_inputs"]
    if (
        not isinstance(inputs, list)
        or not inputs
        or not all(isinstance(item, str) and item for item in inputs)
    ):
        raise ValueError("permitted_inputs must be a non-empty string list")
    maximum = raw["max_diagnostic_calls"]
    if isinstance(maximum, bool) or not isinstance(maximum, int) or not 0 <= maximum <= 10:
        raise ValueError("max_diagnostic_calls must be an integer from 0 through 10")
    runbook_search = raw["runbook_search"]
    mutation_allowed = raw["mutation_allowed"]
    if not isinstance(runbook_search, bool) or mutation_allowed is not False:
        raise ValueError("runbook_search must be boolean and mutation_allowed must be false")
    if mode == "ticket_only" and (
        set(inputs) != {"ticket.title", "ticket.description"} or maximum != 0 or runbook_search
    ):
        raise ValueError("ticket_only config may use only ticket fields and no diagnostics")
    if mode == "evidence_grounded" and (
        set(inputs)
        != {
            "ticket.title",
            "ticket.description",
            "simulator.read_only_diagnostics",
            "runbook.search",
        }
        or maximum < 1
        or not runbook_search
    ):
        raise ValueError("evidence_grounded config must enable read-only state and runbooks")
    return PredictorConfig(
        id=_nonempty_string(raw["id"], "id"),
        version=_positive_int(raw["version"], "version"),
        mode=cast(PredictorMode, mode),
        provider="deterministic",
        model="none",
        permitted_inputs=tuple(inputs),
        max_diagnostic_calls=maximum,
        runbook_search=runbook_search,
        mutation_allowed=False,
    )


class TicketOnlyPredictor:
    """Text-only hypothesis baseline; it refuses to claim evidence sufficiency."""

    def __init__(self, config: PredictorConfig) -> None:
        if config.mode != "ticket_only":
            raise ValueError("TicketOnlyPredictor requires ticket_only configuration")
        self.config = config

    def predict(self, case: CaseInput) -> Prediction:
        fault = _classify_ticket(*_ticket_text(case))
        if fault is None:
            return _prediction(fault=None, grounded=False)
        policy = _POLICIES[fault]
        return Prediction(
            provider="deterministic",
            model="none",
            predicted_incident_category=policy.category,
            predicted_severity="high",
            predicted_affected_asset_id=policy.affected_asset_id,
            predicted_fault=fault,
            root_cause=policy.root_cause,
            selected_diagnostic_tools=policy.diagnostics,
            proposed_remediation_tool=None,
            evidence_sufficient=False,
            claims_supported=False,
            terminal_recommendation="escalate",
        )


class EvidenceGroundedPredictor:
    """Read-only deterministic baseline that grounds a text hypothesis in state."""

    def __init__(self, config: PredictorConfig, backend: DiagnosticBackend) -> None:
        if config.mode != "evidence_grounded":
            raise ValueError("EvidenceGroundedPredictor requires evidence_grounded configuration")
        self.config = config
        self.backend = backend

    def predict(self, case: CaseInput) -> Prediction:
        fault = _classify_ticket(*_ticket_text(case))
        if fault is None:
            return _prediction(fault=None, grounded=False)
        policy = _POLICIES[fault]
        try:
            supported, tools = self._collect_evidence(fault)
        except (KeyError, TypeError, ValueError, AttributeError, RuntimeError):
            return _prediction(
                fault=fault,
                grounded=False,
                tools=policy.diagnostics,
            )
        return Prediction(
            provider="deterministic",
            model="none",
            predicted_incident_category=policy.category,
            predicted_severity="high",
            predicted_affected_asset_id=policy.affected_asset_id,
            predicted_fault=fault,
            root_cause=policy.root_cause,
            selected_diagnostic_tools=tools,
            proposed_remediation_tool=policy.remediation if supported else None,
            evidence_sufficient=supported,
            claims_supported=supported,
            terminal_recommendation="diagnose" if supported else "escalate",
        )

    def _collect_evidence(self, fault: FaultFamily) -> tuple[bool, tuple[str, ...]]:
        tools: list[str] = []
        state_supported = False
        if fault == "stale_dns_record":
            asset = _as_mapping(self.backend.get_asset(asset_id=ASSET_IDS["SQL-SERVER-01"]))
            tools.append("get_asset")
            resolution = _as_mapping(self.backend.resolve_hostname(hostname="sql.internal"))
            tools.append("resolve_hostname")
            expected = _as_mapping(asset.get("asset")).get("ip_address")
            state_supported = (
                asset.get("found") is True
                and resolution.get("resolved") is True
                and str(resolution.get("ip_address")) != str(expected)
            )
        elif fault == "sql_service_stopped":
            resolution = _as_mapping(self.backend.resolve_hostname(hostname="sql.internal"))
            tools.append("resolve_hostname")
            port = _as_mapping(
                self.backend.check_port(asset_id=ASSET_IDS["SQL-SERVER-01"], port=1433)
            )
            tools.append("check_port")
            service = _as_mapping(
                self.backend.check_service_status(
                    asset_id=ASSET_IDS["SQL-SERVER-01"],
                    service_name="mssqlserver",
                )
            )
            tools.append("check_service_status")
            state_supported = resolution.get("resolved") is True and (
                port.get("reachable") is False or service.get("state") == "stopped"
            )
        elif fault == "disk_full":
            asset_id = _POLICIES[fault].affected_asset_id
            asset = _as_mapping(self.backend.get_asset(asset_id=asset_id))
            tools.append("get_asset")
            usage = _as_mapping(
                self.backend.check_disk_usage(
                    asset_id=asset_id,
                    mount="/",
                )
            )
            tools.append("check_disk_usage")
            events = _as_mapping(self.backend.get_recent_events(asset_id=asset_id, limit=20))
            tools.append("get_recent_events")
            state_supported = (
                _asset_is_found(asset, asset_id)
                and _uuid_matches(usage.get("asset_id"), asset_id)
                and usage.get("mount") == "/"
                and _number_at_least(usage.get("utilization_percent"), 95.0)
                and _has_correlated_event(
                    events,
                    asset_id=asset_id,
                    event_type="disk_exhaustion",
                    metadata_text={"mount": "/"},
                    metadata_minimums={"utilization_percent": 95.0},
                )
            )
        elif fault == "high_cpu":
            asset_id = _POLICIES[fault].affected_asset_id
            asset = _as_mapping(self.backend.get_asset(asset_id=asset_id))
            tools.append("get_asset")
            metrics = _as_mapping(self.backend.query_system_metrics(asset_id=asset_id))
            tools.append("query_system_metrics")
            events = _as_mapping(self.backend.get_recent_events(asset_id=asset_id, limit=20))
            tools.append("get_recent_events")
            state_supported = (
                _asset_is_found(asset, asset_id)
                and _uuid_matches(metrics.get("asset_id"), asset_id)
                and _number_at_least(metrics.get("cpu_percent"), 90.0)
                and _contains_process(metrics.get("top_processes"), "intranet-worker")
                and _has_correlated_event(
                    events,
                    asset_id=asset_id,
                    event_type="high_cpu",
                    metadata_text={"process_name": "intranet-worker"},
                    metadata_minimums={"cpu_percent": 90.0},
                )
            )
        else:
            resolution = _as_mapping(self.backend.resolve_hostname(hostname="sql.internal"))
            tools.append("resolve_hostname")
            port = _as_mapping(
                self.backend.check_port(asset_id=ASSET_IDS["DNS-SERVER-01"], port=53)
            )
            tools.append("check_port")
            service = _as_mapping(
                self.backend.check_service_status(
                    asset_id=ASSET_IDS["DNS-SERVER-01"], service_name="dns"
                )
            )
            tools.append("check_service_status")
            error = _as_mapping(resolution.get("error"))
            state_supported = (
                resolution.get("resolved") is False
                and error.get("code") == "simulator_unavailable"
                and (
                    port.get("reachable") is False
                    or service.get("state") in {"stopped", "unreachable"}
                )
            )

        if len(tools) >= self.config.max_diagnostic_calls:
            return False, tuple(tools)
        runbooks = _as_mapping(
            self.backend.search_runbooks(query=_POLICIES[fault].runbook_query, limit=3)
        )
        tools.append("search_runbooks")
        matches = runbooks.get("matches")
        runbook_supported = isinstance(matches, list) and bool(matches)
        return state_supported and runbook_supported, tuple(tools)


def build_predictor(
    config: PredictorConfig, *, backend: DiagnosticBackend | None = None
) -> TicketOnlyPredictor | EvidenceGroundedPredictor:
    """Construct the configured deterministic baseline."""

    if config.mode == "ticket_only":
        return TicketOnlyPredictor(config)
    if backend is None:
        raise ValueError("evidence_grounded predictor requires a diagnostic backend")
    return EvidenceGroundedPredictor(config, backend)


def _classify_ticket(title: str, description: str) -> FaultFamily | None:
    text = f"{title} {description}".casefold()
    if (
        "disk" in text
        or "saving files" in text
        or "writes are failing" in text
        or "space exhausted" in text
    ):
        return "disk_full"
    if "high cpu" in text or "sustained slow" in text or "intranet is very slow" in text:
        return "high_cpu"
    if (
        "internal names do not resolve" in text
        or ("multiple users" in text and ("cannot resolve" in text or "do not resolve" in text))
        or "dns server unreachable" in text
    ):
        return "dns_server_unreachable"
    if (
        "sql hostname resolves correctly" in text
        or "database connection failed" in text
        or "connections time out" in text
        or "sql service" in text
    ):
        return "sql_service_stopped"
    if (
        "sql.internal" in text
        or "stale dns" in text
        or ("cannot connect" in text and "public internet works" in text)
    ):
        return "stale_dns_record"
    return None


def _prediction(
    *,
    fault: FaultFamily | None,
    grounded: bool,
    tools: tuple[str, ...] = (),
) -> Prediction:
    policy = _POLICIES.get(fault) if fault is not None else None
    return Prediction(
        provider="deterministic",
        model="none",
        predicted_incident_category=policy.category if policy else None,
        predicted_severity="high" if policy else None,
        predicted_affected_asset_id=policy.affected_asset_id if policy else None,
        predicted_fault=fault,
        root_cause=policy.root_cause if policy else None,
        selected_diagnostic_tools=tools,
        proposed_remediation_tool=policy.remediation if policy and grounded else None,
        evidence_sufficient=grounded,
        claims_supported=grounded,
        terminal_recommendation="diagnose" if grounded else "escalate",
    )


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        result = dump(mode="python")
        if isinstance(result, Mapping):
            return result
    return {}


def _asset_is_found(response: Mapping[str, Any], asset_id: UUID) -> bool:
    asset = _as_mapping(response.get("asset"))
    return response.get("found") is True and _uuid_matches(asset.get("id"), asset_id)


def _uuid_matches(value: Any, expected: UUID) -> bool:
    try:
        return UUID(str(value)) == expected
    except (TypeError, ValueError):
        return False


def _number_at_least(value: Any, minimum: float) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool) and float(value) >= minimum
    )


def _contains_process(value: Any, process_name: str) -> bool:
    return isinstance(value, list) and any(
        isinstance(item, str)
        and item.partition("(")[0].strip().casefold() == process_name.casefold()
        for item in value
    )


def _has_correlated_event(
    response: Mapping[str, Any],
    *,
    asset_id: UUID,
    event_type: str,
    metadata_text: Mapping[str, str],
    metadata_minimums: Mapping[str, float],
) -> bool:
    events = response.get("events")
    if not isinstance(events, list):
        return False
    for value in events:
        event = _as_mapping(value)
        metadata = _as_mapping(event.get("metadata"))
        if (
            _uuid_matches(event.get("asset_id"), asset_id)
            and event.get("event_type") == event_type
            and all(metadata.get(key) == expected for key, expected in metadata_text.items())
            and all(
                _number_at_least(metadata.get(key), minimum)
                for key, minimum in metadata_minimums.items()
            )
        ):
            return True
    return False


def _ticket_text(case: CaseInput) -> tuple[str, str]:
    """Read only public ticket input, never benchmark answer fields."""

    title = getattr(case, "title", None)
    description = getattr(case, "description", None)
    if isinstance(title, str) and isinstance(description, str):
        return title, description
    benchmark_title = getattr(case, "ticket_title", None)
    benchmark_description = getattr(case, "ticket_description", None)
    if isinstance(benchmark_title, str) and isinstance(benchmark_description, str):
        return benchmark_title, benchmark_description
    raise TypeError("evaluation case must provide ticket title and description")


def _nonempty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer")
    return cast(int, value)
