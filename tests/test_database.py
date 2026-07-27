"""Focused persistence tests using the same metadata on SQLite as production."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select

from backend.database import (
    AuditEventRecord,
    Base,
    DuplicateAssetError,
    DuplicateTicketError,
    SQLAlchemyApprovalStore,
    SQLAlchemyAssetRepository,
    SQLAlchemyAuditRepository,
    SQLAlchemyTicketRepository,
    SQLAlchemyTicketService,
    SQLAlchemyToolCallAuditSink,
    ToolCallRecord,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalStatus,
    Asset,
    AssetType,
    IncidentCategory,
    Severity,
    Ticket,
    TicketStatus,
)
from backend.tools import (
    ApprovalGate,
    ToolAuthorizationError,
    ToolExecutionContext,
    ToolGateway,
)
from simulator import Simulator


def ticket(*, created_at: datetime | None = None, title: str = "SQL unavailable") -> Ticket:
    return Ticket(
        title=title,
        description="Accounting cannot connect.",
        requester="analyst@example.test",
        status=TicketStatus.TRIAGED,
        severity=Severity.HIGH,
        category=IncidentCategory.DATABASE_CONNECTION_FAILURE,
        created_at=created_at or datetime(2026, 7, 26, tzinfo=UTC),
    )


@pytest.fixture
def database(tmp_path):
    engine, factory = create_engine_and_session_factory(
        f"sqlite:///{tmp_path / 'opspilot-test.db'}"
    )
    create_all(engine)
    try:
        yield engine, factory
    finally:
        engine.dispose()


def test_ticket_round_trip_and_chronological_list(database) -> None:
    _, factory = database
    later = ticket(created_at=datetime(2026, 7, 27, tzinfo=UTC), title="Later")
    earlier = ticket(created_at=datetime(2026, 7, 25, tzinfo=UTC), title="Earlier")

    with session_scope(factory) as session:
        repository = SQLAlchemyTicketRepository(session)
        repository.create(later)
        repository.create(earlier)

    with session_scope(factory) as session:
        repository = SQLAlchemyTicketRepository(session)
        assert repository.get(later.id) == later
        assert [item.id for item in repository.list_all()] == [earlier.id, later.id]


def test_transaction_scoped_ticket_service(database) -> None:
    _, factory = database
    service = SQLAlchemyTicketService(factory)
    incident = ticket()

    service.health()
    assert service.create(incident) == incident
    assert service.get(incident.id) == incident
    assert service.list_all() == [incident]


def test_asset_round_trip(database) -> None:
    _, factory = database
    asset = Asset(
        id=uuid4(),
        hostname="SQL-SERVER-01",
        asset_type=AssetType.SERVER,
        ip_address="10.0.0.20",
        operating_system="Windows Server 2025",
        owner="platform@example.test",
        services=["sql"],
    )

    with session_scope(factory) as session:
        repository = SQLAlchemyAssetRepository(session)
        assert repository.create(asset) == asset

    with session_scope(factory) as session:
        repository = SQLAlchemyAssetRepository(session)
        assert repository.get(asset.id) == asset
        assert repository.list_all() == [asset]


def test_duplicate_asset_has_typed_error(database) -> None:
    _, factory = database
    original = Asset(
        id=uuid4(),
        hostname="SQL-SERVER-01",
        asset_type=AssetType.SERVER,
        ip_address="10.0.0.20",
        operating_system="Windows Server 2025",
        services=["sql"],
    )
    duplicate_hostname = original.model_copy(update={"id": uuid4(), "ip_address": "10.0.0.21"})

    with session_scope(factory) as session:
        SQLAlchemyAssetRepository(session).create(original)

    with session_scope(factory) as session, pytest.raises(DuplicateAssetError):
        SQLAlchemyAssetRepository(session).create(duplicate_hostname)


def test_duplicate_ticket_has_typed_error_and_preserves_transaction(database) -> None:
    _, factory = database
    original = ticket()
    independent = ticket(title="Independent")

    with session_scope(factory) as session:
        repository = SQLAlchemyTicketRepository(session)
        repository.create(original)
        with pytest.raises(DuplicateTicketError):
            repository.create(original)
        repository.create(independent)

    with session_scope(factory) as session:
        assert len(SQLAlchemyTicketRepository(session).list_all()) == 2


def test_session_scope_rolls_back_failed_unit_of_work(database) -> None:
    _, factory = database
    pending = ticket()

    with pytest.raises(RuntimeError, match="abort"), session_scope(factory) as session:
        SQLAlchemyTicketRepository(session).create(pending)
        raise RuntimeError("abort")

    with session_scope(factory) as session:
        assert SQLAlchemyTicketRepository(session).get(pending.id) is None


def test_audit_order_is_durable_and_keeps_denied_invalid_outcomes(database) -> None:
    _, factory = database
    incident = ticket()
    timestamp = datetime(2026, 7, 26, tzinfo=UTC)
    with session_scope(factory) as session:
        SQLAlchemyTicketRepository(session).create(incident)
        audit = SQLAlchemyAuditRepository(session)
        for outcome in ("denied", "invalid"):
            audit.append(
                AuditEventRecord(
                    id=uuid4(),
                    ticket_id=incident.id,
                    event_type="tool_call",
                    actor_id="gateway",
                    outcome=outcome,
                    message=f"{outcome} request",
                    payload={"reason": outcome},
                    created_at=timestamp,
                )
            )

    with session_scope(factory) as session:
        events = SQLAlchemyAuditRepository(session).list_for_ticket(incident.id)
        assert [event.outcome for event in events] == ["denied", "invalid"]
        assert [event.sequence for event in events] == sorted(event.sequence for event in events)


def test_gateway_denial_is_persisted_by_durable_audit_sink(database) -> None:
    _, factory = database
    incident = ticket()
    with session_scope(factory) as session:
        SQLAlchemyTicketRepository(session).create(incident)
        gateway = ToolGateway(
            Simulator(),
            audit_sink=SQLAlchemyToolCallAuditSink(session),
        )
        with pytest.raises(ToolAuthorizationError):
            asyncio.run(
                gateway.execute(
                    "resolve_hostname",
                    {"hostname": "SQL-SERVER-01"},
                    ToolExecutionContext(
                        ticket_id=incident.id,
                        agent_role=AgentRole.TRIAGE,
                        actor_id="triage-agent",
                    ),
                )
            )

    with session_scope(factory) as session:
        records = list(session.scalars(select(ToolCallRecord)))
        assert len(records) == 1
        assert records[0].outcome == "denied"
        assert records[0].error_code == "tool_not_allowed"


def test_approval_gate_round_trips_through_durable_store(database) -> None:
    _, factory = database
    incident = ticket()
    simulator = Simulator()
    with session_scope(factory) as session:
        SQLAlchemyTicketRepository(session).create(incident)
        gate = ApprovalGate(store=SQLAlchemyApprovalStore(session))
        gateway = ToolGateway(simulator, approvals=gate)
        approval = gateway.request_approval(
            "restart_service",
            {
                "asset_id": "10000000-0000-4000-8000-000000000005",
                "service_name": "sql",
            },
            ticket_id=incident.id,
            requested_by="remediator-agent",
            reason="Restore the stopped SQL service",
        )
        gate.approve(
            approval.id,
            approved_by="operator@example.test",
            approver_level=ApprovalLevel.OPERATOR,
        )

    with session_scope(factory) as session:
        restored = ApprovalGate(store=SQLAlchemyApprovalStore(session)).get(approval.id)
        assert restored.status is ApprovalStatus.APPROVED
        assert restored.state_revision == simulator.state_revision
        assert restored.approved_by == "operator@example.test"


def test_metadata_contains_initial_migration_tables(database) -> None:
    engine, _ = database
    expected = {
        "approvals",
        "assets",
        "audit_events",
        "remediation_operations",
        "simulator_states",
        "tickets",
        "tool_calls",
        "workflow_runs",
        "workflow_states",
    }
    assert expected == set(Base.metadata.tables)
    assert expected == set(inspect(engine).get_table_names())
    approval_columns = {column["name"] for column in inspect(engine).get_columns("approvals")}
    assert "state_revision" in approval_columns
