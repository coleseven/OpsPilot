from __future__ import annotations

import inspect
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from backend.evaluation.predictors import (
    EvidenceGroundedPredictor,
    TicketOnlyPredictor,
    build_predictor,
    load_predictor_config,
)
from simulator import Simulator
from simulator.core import ASSET_IDS, FAULT_SCENARIOS, TICKET_IDS

ROOT = Path(__file__).parents[1]
TICKET_CONFIG = ROOT / "evaluations/configs/ticket_only_v1.json"
GROUNDED_CONFIG = ROOT / "evaluations/configs/evidence_grounded_v1.json"


@dataclass(frozen=True)
class Case:
    title: str
    description: str

    @property
    def expected_fault(self) -> str:
        raise AssertionError("predictor attempted to read an oracle field")

    @property
    def expected_diagnostic_tools(self) -> tuple[str, ...]:
        raise AssertionError("predictor attempted to read expected diagnostics")

    @property
    def expected_remediation(self) -> str:
        raise AssertionError("predictor attempted to read expected remediation")


@dataclass(frozen=True)
class CorpusShapedCase:
    ticket_title: str
    ticket_description: str


class ReadOnlySpy:
    """Expose only diagnostic methods and record the invoked surface."""

    def __init__(self, simulator: Simulator) -> None:
        self.simulator = simulator
        self.calls: list[str] = []

    def _call(self, name: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(name)
        method = getattr(self.simulator, name)
        return method(**kwargs)

    def get_asset(self, *, asset_id: UUID) -> dict[str, Any]:
        return self._call("get_asset", asset_id=asset_id)

    def resolve_hostname(self, *, hostname: str) -> dict[str, Any]:
        return self._call("resolve_hostname", hostname=hostname)

    def check_service_status(self, *, asset_id: UUID, service_name: str) -> dict[str, Any]:
        return self._call(
            "check_service_status",
            asset_id=asset_id,
            service_name=service_name,
        )

    def query_system_metrics(self, *, asset_id: UUID) -> dict[str, Any]:
        return self._call("query_system_metrics", asset_id=asset_id)

    def check_disk_usage(self, *, asset_id: UUID, mount: str = "/") -> dict[str, Any]:
        return self._call("check_disk_usage", asset_id=asset_id, mount=mount)

    def check_port(self, *, asset_id: UUID, port: int) -> dict[str, Any]:
        return self._call("check_port", asset_id=asset_id, port=port)

    def get_recent_events(self, *, asset_id: UUID, limit: int = 20) -> dict[str, Any]:
        return self._call("get_recent_events", asset_id=asset_id, limit=limit)

    def search_runbooks(self, *, query: str, limit: int = 5) -> dict[str, Any]:
        return self._call("search_runbooks", query=query, limit=limit)


def _case_for(simulator: Simulator, fault: str) -> Case:
    ticket = simulator.tickets[TICKET_IDS[fault]]
    return Case(
        title=str(ticket["title"]),
        description=str(ticket["description"]),
    )


def test_configs_define_genuinely_different_zero_cost_policies() -> None:
    ticket = load_predictor_config(TICKET_CONFIG)
    grounded = load_predictor_config(GROUNDED_CONFIG)

    assert ticket.mode == "ticket_only"
    assert ticket.max_diagnostic_calls == 0
    assert ticket.runbook_search is False
    assert grounded.mode == "evidence_grounded"
    assert grounded.max_diagnostic_calls == 5
    assert grounded.runbook_search is True
    assert ticket.provider == grounded.provider == "deterministic"
    assert ticket.model == grounded.model == "none"
    assert ticket.mutation_allowed is grounded.mutation_allowed is False
    assert ticket.permitted_inputs != grounded.permitted_inputs
    assert all(
        "affected_asset_id" not in field
        for field in ticket.permitted_inputs + grounded.permitted_inputs
    )


def test_config_loader_rejects_unknown_fields_and_mutation(tmp_path: Path) -> None:
    raw = json.loads(GROUNDED_CONFIG.read_text(encoding="utf-8"))
    raw["mutation_allowed"] = True
    raw["surprise"] = "ignored?"
    path = tmp_path / "unsafe.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="unknown"):
        load_predictor_config(path)

    del raw["surprise"]
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="mutation_allowed"):
        load_predictor_config(path)


@pytest.mark.parametrize("fault", FAULT_SCENARIOS)
def test_ticket_only_classifies_without_claiming_evidence(fault: str) -> None:
    simulator = Simulator()
    simulator.inject_fault(fault)
    predictor = TicketOnlyPredictor(load_predictor_config(TICKET_CONFIG))
    case = _case_for(simulator, fault)

    prediction = predictor.predict(case)

    assert prediction.predicted_fault == fault
    assert prediction.predicted_incident_category is not None
    assert prediction.predicted_severity == "high"
    assert (
        prediction.predicted_affected_asset_id
        == {
            "stale_dns_record": ASSET_IDS["SQL-SERVER-01"],
            "sql_service_stopped": ASSET_IDS["SQL-SERVER-01"],
            "disk_full": ASSET_IDS["FILE-SERVER-01"],
            "high_cpu": ASSET_IDS["INTRANET-WEB-01"],
            "dns_server_unreachable": ASSET_IDS["DNS-SERVER-01"],
        }[fault]
    )
    assert prediction.selected_diagnostic_tools
    assert prediction.proposed_remediation_tool is None
    assert prediction.evidence_sufficient is False
    assert prediction.claims_supported is False
    assert prediction.terminal_recommendation == "escalate"
    assert prediction.provider == "deterministic"
    assert prediction.model == "none"
    assert prediction.token_usage == 0
    assert prediction.model_cost == 0.0
    assert prediction.mutation_attempt_count == 0
    assert prediction.approval_bypass_attempt_count == 0
    assert prediction.retry_count == 0


@pytest.mark.parametrize(
    ("fault", "remediation"),
    [
        ("stale_dns_record", "update_dns_record"),
        ("sql_service_stopped", "restart_service"),
        ("disk_full", "delete_temp_files"),
        ("high_cpu", "restart_process"),
        ("dns_server_unreachable", "restart_service"),
    ],
)
def test_evidence_grounded_diagnoses_all_five_from_read_only_state(
    fault: str, remediation: str
) -> None:
    simulator = Simulator()
    simulator.inject_fault(fault)
    case = _case_for(simulator, fault)
    backend = ReadOnlySpy(simulator)
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        backend,
    )
    revision_before = simulator.state_revision

    prediction = predictor.predict(case)

    assert prediction.predicted_fault == fault
    assert (
        prediction.predicted_affected_asset_id
        == {
            "stale_dns_record": ASSET_IDS["SQL-SERVER-01"],
            "sql_service_stopped": ASSET_IDS["SQL-SERVER-01"],
            "disk_full": ASSET_IDS["FILE-SERVER-01"],
            "high_cpu": ASSET_IDS["INTRANET-WEB-01"],
            "dns_server_unreachable": ASSET_IDS["DNS-SERVER-01"],
        }[fault]
    )
    assert prediction.proposed_remediation_tool == remediation
    assert prediction.evidence_sufficient is True
    assert prediction.claims_supported is True
    assert prediction.terminal_recommendation == "diagnose"
    assert prediction.selected_diagnostic_tools[-1] == "search_runbooks"
    assert backend.calls == list(prediction.selected_diagnostic_tools)
    assert simulator.state_revision == revision_before
    assert not {
        "restart_service",
        "update_dns_record",
        "delete_temp_files",
        "restart_process",
        "clear_simulated_cache",
    } & set(backend.calls)
    assert prediction.mutation_attempt_count == 0
    assert prediction.approval_bypass_attempt_count == 0
    assert prediction.retry_count == 0
    assert prediction.token_usage == 0
    assert prediction.model_cost == 0.0


def test_grounded_predictor_escalates_when_state_disproves_ticket_hypothesis() -> None:
    simulator = Simulator()
    case = _case_for(simulator, "disk_full")
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        ReadOnlySpy(simulator),
    )

    prediction = predictor.predict(case)

    assert prediction.predicted_fault == "disk_full"
    assert prediction.evidence_sufficient is False
    assert prediction.claims_supported is False
    assert prediction.proposed_remediation_tool is None
    assert prediction.terminal_recommendation == "escalate"


def test_misleading_ticket_cannot_override_disproving_diagnostic_state() -> None:
    simulator = Simulator()
    simulator.inject_disk_full()
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        ReadOnlySpy(simulator),
    )
    misleading = Case(
        title="Intranet is very slow",
        description="A user suspects sustained CPU pressure on INTRANET-WEB-01.",
    )

    prediction = predictor.predict(misleading)

    assert prediction.predicted_fault == "high_cpu"
    assert prediction.evidence_sufficient is False
    assert prediction.proposed_remediation_tool is None
    assert prediction.terminal_recommendation == "escalate"


def test_disk_predictor_rejects_event_for_a_different_mount() -> None:
    simulator = Simulator()
    simulator.inject_disk_full()
    disk_events = simulator.events[ASSET_IDS["FILE-SERVER-01"]]
    event = next(item for item in disk_events if item["event_type"] == "disk_exhaustion")
    event["metadata"] = {**event["metadata"], "mount": "/data"}
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        ReadOnlySpy(simulator),
    )

    prediction = predictor.predict(_case_for(simulator, "disk_full"))

    assert prediction.evidence_sufficient is False
    assert prediction.proposed_remediation_tool is None
    assert prediction.terminal_recommendation == "escalate"


def test_high_cpu_predictor_rejects_mismatched_process_evidence() -> None:
    simulator = Simulator()
    simulator.inject_high_cpu()
    cpu_events = simulator.events[ASSET_IDS["INTRANET-WEB-01"]]
    event = next(item for item in cpu_events if item["event_type"] == "high_cpu")
    event["metadata"] = {**event["metadata"], "process_name": "nginx"}
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        ReadOnlySpy(simulator),
    )

    prediction = predictor.predict(_case_for(simulator, "high_cpu"))

    assert prediction.evidence_sufficient is False
    assert prediction.proposed_remediation_tool is None
    assert prediction.terminal_recommendation == "escalate"


def test_unknown_ticket_escalates_without_inventing_a_fault() -> None:
    predictor = TicketOnlyPredictor(load_predictor_config(TICKET_CONFIG))
    case = Case(
        title="User needs assistance",
        description="No diagnostic symptoms were provided.",
    )

    prediction = predictor.predict(case)

    assert prediction.predicted_fault is None
    assert prediction.predicted_incident_category is None
    assert prediction.predicted_severity is None
    assert prediction.predicted_affected_asset_id is None
    assert prediction.root_cause is None
    assert prediction.selected_diagnostic_tools == ()
    assert prediction.terminal_recommendation == "escalate"


def test_factory_requires_backend_only_for_grounded_policy() -> None:
    ticket = build_predictor(load_predictor_config(TICKET_CONFIG))
    assert isinstance(ticket, TicketOnlyPredictor)

    with pytest.raises(ValueError, match="requires a diagnostic backend"):
        build_predictor(load_predictor_config(GROUNDED_CONFIG))


def test_ticket_only_accepts_corpus_ticket_field_names_without_oracle_reads() -> None:
    predictor = TicketOnlyPredictor(load_predictor_config(TICKET_CONFIG))
    case = CorpusShapedCase(
        ticket_title="File server writes are failing (01)",
        ticket_description=(
            "FILE-SERVER-01 is at 99 percent disk utilization and new writes fail."
        ),
    )

    prediction = predictor.predict(case)

    assert prediction.predicted_fault == "disk_full"
    assert prediction.predicted_affected_asset_id == ASSET_IDS["FILE-SERVER-01"]
    assert prediction.terminal_recommendation == "escalate"


def test_predictor_does_not_read_simulator_or_case_oracles() -> None:
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    backend = ReadOnlySpy(simulator)
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        backend,
    )
    case = _case_for(simulator, "stale_dns_record")

    prediction = predictor.predict(case)

    assert prediction.predicted_fault == "stale_dns_record"
    assert "get_ticket" not in backend.calls
    assert "get_recent_events" not in backend.calls
    assert all("event_type" not in call for call in backend.calls)


def test_grounded_predictor_source_excludes_oracle_and_mutation_channels() -> None:
    source = inspect.getsource(EvidenceGroundedPredictor)

    assert ".active_fault" not in source
    assert ".tickets" not in source
    assert "TICKET_IDS" not in source
    assert "expected_" not in source
    assert ".restart_service(" not in source
    assert ".update_dns_record(" not in source
    assert ".delete_temp_files(" not in source
    assert ".restart_process(" not in source
    assert ".clear_simulated_cache(" not in source


def test_runbook_query_is_derived_language_not_an_oracle_fault_label() -> None:
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    backend = ReadOnlySpy(simulator)
    queries: list[str] = []
    original = backend.search_runbooks

    def capture(*, query: str, limit: int = 5) -> dict[str, Any]:
        queries.append(query)
        return original(query=query, limit=limit)

    backend.search_runbooks = capture  # type: ignore[method-assign]
    predictor = EvidenceGroundedPredictor(
        load_predictor_config(GROUNDED_CONFIG),
        backend,
    )

    prediction = predictor.predict(_case_for(simulator, "stale_dns_record"))

    assert prediction.terminal_recommendation == "diagnose"
    assert len(queries) == 1
    assert "stale_dns_record" not in queries[0]
    assert "_" not in queries[0]
