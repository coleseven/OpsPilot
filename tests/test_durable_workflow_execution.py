"""End-to-end restart and replay tests for database-backed workflow execution."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import func, select

from backend.api.approval_schemas import ApproverIdentity
from backend.config import Settings
from backend.database import (
    ApprovalRecord,
    RemediationOperationRecord,
    SimulatorStateRecord,
    SQLAlchemyTicketRepository,
    ToolCallRecord,
    WorkflowRunRecord,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.database.models import AssetRecord, TicketRecord
from backend.main import create_app
from backend.models import ApprovalLevel, Ticket, TicketStatus
from simulator import FAULT_SCENARIOS, Simulator
from simulator.core import TICKET_IDS
from tests.api_client import ApiClient

APPROVER_TOKEN = "durable-workflow-approver-token"


def _seed_database(database_url: str, simulator: Simulator, family: str) -> None:
    engine, session_factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    with session_scope(session_factory) as session:
        SQLAlchemyTicketRepository(session).create(Ticket(**simulator.tickets[TICKET_IDS[family]]))
    engine.dispose()


def _app(database_url: str, simulator: Simulator | None = None):
    return create_app(
        settings=Settings(database_url=database_url),
        simulator=simulator,
        approver_tokens={
            APPROVER_TOKEN: ApproverIdentity(
                actor_id="durable-admin@example.test",
                approval_level=ApprovalLevel.ADMIN,
            )
        },
    )


@pytest.mark.parametrize("family", FAULT_SCENARIOS)
def test_all_five_database_workflows_survive_restart_and_reject_replay(
    tmp_path: Path,
    family: str,
) -> None:
    database_url = f"sqlite:///{tmp_path / f'{family}.db'}"
    simulator = Simulator()
    simulator.inject_fault(family)
    revision_before = simulator.state_revision
    ticket_id = TICKET_IDS[family]
    _seed_database(database_url, simulator, family)

    first_app = _app(database_url, simulator)
    try:
        client = ApiClient(first_app)
        prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
        assert prepared.status_code == 200
        approval_id = UUID(prepared.json()["approval_id"])
    finally:
        first_app.state.database_engine.dispose()

    approval_app = _app(database_url, Simulator())
    try:
        approved = ApiClient(approval_app).post(
            f"/api/approvals/{approval_id}/approve",
            headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
            json={},
        )
        assert approved.status_code == 200
    finally:
        approval_app.state.database_engine.dispose()

    completion_app = _app(database_url, Simulator())
    try:
        completed = ApiClient(completion_app).post(
            f"/api/workflows/{ticket_id}/complete",
            json={},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == TicketStatus.RESOLVED
        assert completion_app.state.simulator.state_revision == revision_before + 1
    finally:
        completion_app.state.database_engine.dispose()

    restarted_app = _app(database_url, Simulator())
    try:
        restarted = ApiClient(restarted_app)
        fetched = restarted.get(f"/api/workflows/{ticket_id}")
        replay = restarted.post(f"/api/workflows/{ticket_id}/complete", json={})
        audit = restarted.get(f"/api/workflows/{ticket_id}/audit")

        assert fetched.status_code == 200
        assert fetched.json()["status"] == TicketStatus.RESOLVED
        assert replay.status_code == 409
        assert restarted_app.state.simulator.active_fault == family
        assert restarted_app.state.simulator.state_revision == revision_before + 1
        assert audit.status_code == 200
        assert len([item for item in audit.json()["tool_calls"] if item["state_changing"]]) == 1
    finally:
        restarted_app.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            operation_count = session.scalar(
                select(func.count()).select_from(RemediationOperationRecord)
            )
            write_count = session.scalar(
                select(func.count())
                .select_from(ToolCallRecord)
                .where(ToolCallRecord.state_changing.is_(True))
            )
            state = session.get(SimulatorStateRecord, "default")
            assert operation_count == 1
            assert write_count == 1
            assert state is not None
            assert state.state_revision == revision_before + 1
    finally:
        engine.dispose()


def test_database_simulator_controls_persist_across_process_restart(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'controls.db'}"
    engine, _ = create_engine_and_session_factory(database_url)
    create_all(engine)
    engine.dispose()
    settings = Settings(
        database_url=database_url,
        enable_simulator_controls=True,
        admin_token="durable-simulator-admin-token",
    )
    app = create_app(settings=settings)
    try:
        response = ApiClient(app).post(
            "/api/simulator/faults/high_cpu",
            headers={"X-Admin-Token": "durable-simulator-admin-token"},
        )
        assert response.status_code == 200
    finally:
        app.state.database_engine.dispose()

    restarted = create_app(settings=settings)
    try:
        state = ApiClient(restarted).get("/api/simulator/state")
        assert state.status_code == 200
        assert state.json()["active_fault"] == "high_cpu"
    finally:
        restarted.state.database_engine.dispose()


def test_expired_approved_database_workflow_escalates_without_claim(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'expired.db'}"
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    ticket_id = TICKET_IDS["stale_dns_record"]
    _seed_database(database_url, simulator, "stale_dns_record")
    app = _app(database_url, simulator)
    try:
        client = ApiClient(app)
        prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
        approval_id = UUID(prepared.json()["approval_id"])
        approved = client.post(
            f"/api/approvals/{approval_id}/approve",
            headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
            json={},
        )
        assert approved.status_code == 200
    finally:
        app.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    with session_scope(session_factory) as session:
        record = session.get(ApprovalRecord, approval_id)
        assert record is not None
        record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    engine.dispose()

    restarted = _app(database_url)
    try:
        completed = ApiClient(restarted).post(
            f"/api/workflows/{ticket_id}/complete",
            json={},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == TicketStatus.ESCALATED
        assert restarted.state.simulator.dns_records["sql.internal"] == "10.20.0.110"
    finally:
        restarted.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            approval = session.get(ApprovalRecord, approval_id)
            operation_count = session.scalar(
                select(func.count()).select_from(RemediationOperationRecord)
            )
            assert approval is not None
            assert approval.status == "expired"
            assert operation_count == 0
    finally:
        engine.dispose()


def test_demo_catalog_bootstrap_is_complete_and_never_overwrites_rows(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'bootstrap.db'}"
    engine, session_factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    protected_id = TICKET_IDS["stale_dns_record"]
    simulator = Simulator()
    with session_scope(session_factory) as session:
        ticket = Ticket(**simulator.tickets[protected_id]).model_copy(
            update={"title": "User-owned title"}
        )
        SQLAlchemyTicketRepository(session).create(ticket)
    engine.dispose()

    app = _app(database_url, simulator)
    try:
        tickets = ApiClient(app).get("/api/tickets")
        assert tickets.status_code == 200
        by_id = {item["id"]: item for item in tickets.json()}
        assert len(by_id) == 5
        assert by_id[str(protected_id)]["title"] == "User-owned title"
    finally:
        app.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            assert session.scalar(select(func.count()).select_from(TicketRecord)) == 5
            assert session.scalar(select(func.count()).select_from(AssetRecord)) == 7
    finally:
        engine.dispose()


def test_interrupted_dispatch_rolls_back_claim_and_can_retry_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SimulatedProcessLoss(BaseException):
        pass

    database_url = f"sqlite:///{tmp_path / 'interrupted.db'}"
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    ticket_id = TICKET_IDS["stale_dns_record"]
    _seed_database(database_url, simulator, "stale_dns_record")
    app = _app(database_url, simulator)
    client = ApiClient(app)
    prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
    approval_id = UUID(prepared.json()["approval_id"])
    approved = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
        json={},
    )
    assert approved.status_code == 200

    original = Simulator.update_dns_record

    def interrupted(self: Simulator, **payload):
        original(self, **payload)
        raise SimulatedProcessLoss

    monkeypatch.setattr(Simulator, "update_dns_record", interrupted)
    with pytest.raises(SimulatedProcessLoss):
        asyncio.run(app.state.workflow_service.complete(ticket_id))
    app.state.database_engine.dispose()
    monkeypatch.setattr(Simulator, "update_dns_record", original)

    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            approval = session.get(ApprovalRecord, approval_id)
            assert approval is not None
            assert approval.status == "approved"
            assert session.scalar(select(func.count()).select_from(RemediationOperationRecord)) == 0
            state = session.get(SimulatorStateRecord, "default")
            assert state is not None
            assert state.snapshot["dns_records"]["sql.internal"] == "10.20.0.110"
    finally:
        engine.dispose()

    restarted = _app(database_url)
    try:
        completed = ApiClient(restarted).post(
            f"/api/workflows/{ticket_id}/complete",
            json={},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == TicketStatus.RESOLVED
    finally:
        restarted.state.database_engine.dispose()


@pytest.mark.parametrize("state_change", ["reset", "different_fault"])
def test_state_change_after_approval_rejects_and_terminally_escalates(
    tmp_path: Path,
    state_change: str,
) -> None:
    database_url = f"sqlite:///{tmp_path / f'stale-{state_change}.db'}"
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    ticket_id = TICKET_IDS["stale_dns_record"]
    _seed_database(database_url, simulator, "stale_dns_record")
    app = _app(database_url, simulator)
    try:
        client = ApiClient(app)
        prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
        approval_id = UUID(prepared.json()["approval_id"])
        approved = client.post(
            f"/api/approvals/{approval_id}/approve",
            headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
            json={},
        )
        assert approved.status_code == 200

        if state_change == "reset":
            app.state.simulator.reset()
        else:
            app.state.simulator.inject_fault("high_cpu")

        completed = client.post(f"/api/workflows/{ticket_id}/complete", json={})
        assert completed.status_code == 200
        assert completed.json()["status"] == TicketStatus.ESCALATED
    finally:
        app.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            approval = session.get(ApprovalRecord, approval_id)
            assert approval is not None
            assert approval.status == "rejected"
            assert session.scalar(select(func.count()).select_from(RemediationOperationRecord)) == 0
    finally:
        engine.dispose()


def test_corrupt_durable_simulator_snapshot_makes_workflows_unavailable(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'corrupt.db'}"
    engine, session_factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    engine.dispose()
    seeded = _app(database_url)
    seeded.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    with session_scope(session_factory) as session:
        state = session.get(SimulatorStateRecord, "default")
        assert state is not None
        state.snapshot = {**state.snapshot, "unexpected": "hidden state"}
    engine.dispose()

    app = _app(database_url)
    try:
        response = ApiClient(app).get(f"/api/workflows/{TICKET_IDS['stale_dns_record']}")
        readiness = ApiClient(app).get("/health/ready")
        assert response.status_code == 503
        assert response.json()["code"] == "workflow_unavailable"
        assert readiness.status_code == 503
        assert readiness.json()["message"] == "Durable workflow runtime is unavailable"
    finally:
        app.state.database_engine.dispose()


def test_readiness_live_probe_detects_post_startup_snapshot_corruption(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'live-corrupt.db'}"
    engine, _ = create_engine_and_session_factory(database_url)
    create_all(engine)
    engine.dispose()
    app = _app(database_url)
    client = ApiClient(app)
    assert client.get("/health/ready").status_code == 200

    engine, session_factory = create_engine_and_session_factory(database_url)
    with session_scope(session_factory) as session:
        state = session.get(SimulatorStateRecord, "default")
        assert state is not None
        state.snapshot = {**state.snapshot, "unexpected": "hidden state"}
    engine.dispose()

    try:
        readiness = client.get("/health/ready")
        assert readiness.status_code == 503
        assert readiness.json()["message"] == "Durable workflow runtime is unavailable"
    finally:
        app.state.database_engine.dispose()


@pytest.mark.parametrize("failure_mode", ["timeout", "exception"])
def test_post_approval_uncertainty_is_durable_and_reported_for_reconciliation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    database_url = f"sqlite:///{tmp_path / f'indeterminate-{failure_mode}.db'}"
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    ticket_id = TICKET_IDS["stale_dns_record"]
    _seed_database(database_url, simulator, "stale_dns_record")
    app = _app(database_url, simulator)
    client = ApiClient(app)
    prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
    approval_id = UUID(prepared.json()["approval_id"])
    approved = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
        json={},
    )
    assert approved.status_code == 200

    original = Simulator.update_dns_record
    if failure_mode == "timeout":

        async def uncertain_write(self: Simulator, **payload):
            await asyncio.sleep(0.05)
            return original(self, **payload)

        app.state.workflow_service.async_timeout_seconds = 0.001
    else:

        def uncertain_write(self: Simulator, **payload):
            raise RuntimeError("simulated post-approval backend failure")

    monkeypatch.setattr(Simulator, "update_dns_record", uncertain_write)
    completed = client.post(f"/api/workflows/{ticket_id}/complete", json={})
    report_response = client.get(f"/api/workflows/{ticket_id}/report")

    assert completed.status_code == 200
    completed_body = completed.json()
    assert completed_body["status"] == TicketStatus.ESCALATED
    assert completed_body["remediation_tool_call_id"] is not None
    assert report_response.status_code == 200
    report = report_response.json()
    assert report["remediation"]["tool_call"]["outcome"] == "indeterminate"
    operation = report["operation_claim"]["operation"]
    assert operation["outcome"] == "indeterminate"
    assert operation["reconciliation_required"] is True
    assert operation["tool_call_id"] == report["remediation"]["tool_call"]["id"]
    assert operation["state_revision_after"] is None

    app.state.database_engine.dispose()
    engine, session_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(session_factory) as session:
            durable_run = session.get(WorkflowRunRecord, ticket_id)
            durable_operation = session.scalar(select(RemediationOperationRecord))
            mutation = session.scalar(
                select(ToolCallRecord).where(ToolCallRecord.state_changing.is_(True))
            )
            assert durable_run is not None
            assert durable_operation is not None
            assert mutation is not None
            assert durable_run.write_state == "indeterminate"
            assert durable_run.remediation_tool_call_id == mutation.id
            assert durable_run.remediation_state_revision is None
            assert durable_operation.outcome == "indeterminate"
            assert durable_operation.reconciliation_required is True
            assert durable_operation.tool_call_id == mutation.id
            assert mutation.outcome == "indeterminate"
    finally:
        engine.dispose()


def test_report_rejects_durable_outcome_that_understates_indeterminate_audit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'understated-indeterminate.db'}"
    simulator = Simulator()
    simulator.inject_stale_dns_record()
    ticket_id = TICKET_IDS["stale_dns_record"]
    _seed_database(database_url, simulator, "stale_dns_record")
    app = _app(database_url, simulator)
    client = ApiClient(app)
    prepared = client.post(f"/api/workflows/{ticket_id}/prepare", json={})
    approval_id = UUID(prepared.json()["approval_id"])
    assert (
        client.post(
            f"/api/approvals/{approval_id}/approve",
            headers={"Authorization": f"Bearer {APPROVER_TOKEN}"},
            json={},
        ).status_code
        == 200
    )

    def uncertain_write(self: Simulator, **payload):
        raise RuntimeError("simulated uncertain dispatch")

    monkeypatch.setattr(Simulator, "update_dns_record", uncertain_write)
    assert client.post(f"/api/workflows/{ticket_id}/complete", json={}).status_code == 200
    app.state.database_engine.dispose()

    engine, session_factory = create_engine_and_session_factory(database_url)
    with session_scope(session_factory) as session:
        durable_run = session.get(WorkflowRunRecord, ticket_id)
        durable_operation = session.scalar(select(RemediationOperationRecord))
        assert durable_run is not None
        assert durable_operation is not None
        durable_run.write_state = "failed"
        durable_operation.outcome = "failed"
        durable_operation.reconciliation_required = False
    engine.dispose()

    restarted = _app(database_url)
    try:
        response = ApiClient(restarted).get(f"/api/workflows/{ticket_id}/report")
        assert response.status_code == 503
        assert response.json()["message"] == (
            "durable operation understates an indeterminate tool outcome"
        )
    finally:
        restarted.state.database_engine.dispose()
