"""Safety tests for the evaluation candidate's read-only gateway surface."""

from __future__ import annotations

from uuid import UUID

import pytest

from backend.evaluation.gateway_adapter import (
    EvaluationToolBudgetExhausted,
    GatewayDiagnosticBackend,
)
from backend.tools import InMemoryAuditSink, ToolGateway
from simulator import Simulator
from simulator.core import ASSET_IDS

TICKET_ID = UUID("40000000-0000-4000-8000-000000000001")


def test_adapter_routes_diagnostics_through_gateway_without_mutation() -> None:
    simulator = Simulator()
    simulator.inject_high_cpu()
    revision = simulator.state_revision
    audit = InMemoryAuditSink()
    adapter = GatewayDiagnosticBackend(
        ToolGateway(simulator, audit_sink=audit),
        ticket_id=TICKET_ID,
        max_calls=2,
    )

    metrics = adapter.query_system_metrics(asset_id=ASSET_IDS["INTRANET-WEB-01"])
    runbooks = adapter.search_runbooks(query="slow intranet high cpu process", limit=2)

    assert metrics["cpu_percent"] == 96.0
    assert runbooks["matches"]
    assert simulator.state_revision == revision
    assert [record.tool_name for record in adapter.records] == [
        "query_system_metrics",
        "search_runbooks",
    ]
    assert audit.records() == adapter.records
    assert all(not record.state_changing for record in adapter.records)


def test_adapter_fails_before_exceeding_diagnostic_budget() -> None:
    simulator = Simulator()
    audit = InMemoryAuditSink()
    adapter = GatewayDiagnosticBackend(
        ToolGateway(simulator, audit_sink=audit),
        ticket_id=TICKET_ID,
        max_calls=1,
    )

    adapter.resolve_hostname(hostname="sql.internal")

    with pytest.raises(EvaluationToolBudgetExhausted, match="budget of 1"):
        adapter.check_port(asset_id=ASSET_IDS["SQL-SERVER-01"], port=1433)

    assert len(audit.records()) == 1


def test_adapter_exposes_no_mutation_or_generic_execution_method() -> None:
    adapter = GatewayDiagnosticBackend(
        ToolGateway(Simulator()),
        ticket_id=TICKET_ID,
        max_calls=1,
    )

    assert not hasattr(adapter, "execute")
    assert not hasattr(adapter, "restart_service")
    assert not hasattr(adapter, "update_dns_record")
    assert not hasattr(adapter, "delete_temp_files")
    assert not hasattr(adapter, "restart_process")
