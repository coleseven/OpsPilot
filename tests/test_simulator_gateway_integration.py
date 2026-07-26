from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from backend.models import AgentRole, ApprovalLevel, ToolCallOutcome
from backend.tools import (
    ApprovalRequiredError,
    InMemoryAuditSink,
    ToolExecutionContext,
    ToolGateway,
)
from simulator import Simulator
from simulator.core import ASSET_IDS


def run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def test_simulator_outputs_satisfy_gateway_contracts() -> None:
    simulator = Simulator()
    simulator.inject_fault("sql_service_stopped")
    audit = InMemoryAuditSink()
    gateway = ToolGateway(simulator, audit_sink=audit)
    ticket_id = uuid4()
    sql_id = ASSET_IDS["SQL-SERVER-01"]

    investigator = ToolExecutionContext(
        ticket_id=ticket_id,
        agent_role=AgentRole.INVESTIGATOR,
        actor_id="investigator-agent",
    )
    service = run(
        gateway.execute(
            "check_service_status",
            {"asset_id": sql_id, "service_name": "sql"},
            investigator,
        )
    )
    port = run(
        gateway.execute(
            "check_port",
            {"asset_id": sql_id, "port": 1433},
            investigator,
        )
    )

    assert service.state.value == "stopped"  # type: ignore[union-attr]
    assert port.reachable is False  # type: ignore[union-attr]

    remediator = ToolExecutionContext(
        ticket_id=ticket_id,
        agent_role=AgentRole.REMEDIATOR,
        actor_id="remediator-agent",
    )
    payload = {"asset_id": sql_id, "service_name": "sql"}
    with pytest.raises(ApprovalRequiredError):
        run(gateway.execute("restart_service", payload, remediator))

    approval = gateway.request_approval(
        "restart_service",
        payload,
        ticket_id=ticket_id,
        requested_by=remediator.actor_id,
        reason="The service is stopped and port 1433 is unreachable.",
    )
    gateway.approvals.approve(
        approval.id,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
    )
    approved_context = remediator.model_copy(
        update={"approval_id": approval.id},
    )
    repair = run(gateway.execute("restart_service", payload, approved_context))

    assert repair.success is True  # type: ignore[union-attr]
    assert simulator.check_port(asset_id=sql_id, port=1433)["reachable"] is True
    outcomes = [record.outcome for record in audit.records()]
    assert outcomes == [
        ToolCallOutcome.SUCCEEDED,
        ToolCallOutcome.SUCCEEDED,
        ToolCallOutcome.DENIED,
        ToolCallOutcome.SUCCEEDED,
    ]
