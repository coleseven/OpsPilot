"""Restart, concurrency, and irreversible-claim tests for durable workflow runs."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from backend.database import (
    RemediationOperationConflictError,
    RemediationOperationRecord,
    SQLAlchemyApprovalStore,
    SQLAlchemyTicketRepository,
    SQLAlchemyWorkflowRunRepository,
    WorkflowRunClaimError,
    WorkflowRunConflictError,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.database.models import ApprovalRecord
from backend.models import (
    ApprovalLevel,
    ApprovalStatus,
    FaultFamily,
    Ticket,
    TicketStatus,
)
from backend.tools import ApprovalGate, ToolGateway
from backend.workflow import (
    DeterministicWorkflowService,
    DurableWorkflowRun,
    WorkflowWriteState,
    build_durable_workflow_run,
)
from simulator import Simulator
from simulator.core import TICKET_IDS


def _prepared_snapshot() -> tuple[Ticket, object, DurableWorkflowRun]:
    now = datetime.now(UTC)
    simulator = Simulator()
    simulator.inject_fault(FaultFamily.STALE_DNS_RECORD.value)
    gate = ApprovalGate()
    service = DeterministicWorkflowService(
        ToolGateway(simulator, approvals=gate),
        clock=lambda: now,
    )
    ticket = Ticket.model_validate(
        simulator.tickets[TICKET_IDS[FaultFamily.STALE_DNS_RECORD.value]]
    )
    view = asyncio.run(service.prepare(ticket, FaultFamily.STALE_DNS_RECORD))
    assert view.approval_id is not None
    assert view.approval_request is not None
    approval = gate.approve(
        view.approval_id,
        approved_by="admin@example.test",
        approver_level=ApprovalLevel.ADMIN,
        now=now,
    )
    snapshot = build_durable_workflow_run(
        view,
        runtime_epoch=uuid4(),
        remediation_tool_name=view.approval_request.tool_name,
        remediation_payload=view.approval_request.payload,
        created_at=now,
        updated_at=now,
    )
    return ticket, approval, snapshot


def _seed(
    database_url: str,
    *,
    approve: bool = True,
) -> tuple[UUID, DurableWorkflowRun]:
    ticket, approval, snapshot = _prepared_snapshot()
    if not approve:
        approval = approval.model_copy(
            update={
                "status": ApprovalStatus.PENDING,
                "approved_by": None,
                "approver_level": None,
                "decided_at": None,
            }
        )
    engine, factory = create_engine_and_session_factory(database_url)
    create_all(engine)
    with session_scope(factory) as session:
        SQLAlchemyTicketRepository(session).create(ticket)
        SQLAlchemyApprovalStore(session).save(approval)
        stored = SQLAlchemyWorkflowRunRepository(session).create(snapshot)
    engine.dispose()
    return ticket.id, stored


def _claimed(snapshot: DurableWorkflowRun, operation_id: UUID) -> DurableWorkflowRun:
    claimed_at = snapshot.updated_at + timedelta(seconds=1)
    claimed_view = snapshot.view.model_copy(
        update={
            "status": TicketStatus.REMEDIATING,
            "revision": snapshot.workflow_revision + 2,
        }
    )
    return snapshot.model_copy(
        update={
            "status": TicketStatus.REMEDIATING,
            "workflow_revision": snapshot.workflow_revision + 2,
            "storage_revision": snapshot.storage_revision + 1,
            "view": claimed_view,
            "write_state": WorkflowWriteState.CLAIMED,
            "write_claim_token": operation_id,
            "write_claimed_at": claimed_at,
            "updated_at": claimed_at,
        }
    )


def test_restart_round_trip_restores_the_complete_exact_context(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'restart.db'}"
    ticket_id, expected = _seed(database_url)

    restarted_engine, restarted_factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(restarted_factory) as session:
            restored = SQLAlchemyWorkflowRunRepository(session).get(ticket_id)
            assert restored == expected
            assert restored.runtime_epoch == expected.runtime_epoch
            assert restored.remediation_payload == expected.remediation_payload
            assert restored.approval_payload_digest == expected.approval_payload_digest
            assert restored.view.evidence == expected.view.evidence
    finally:
        restarted_engine.dispose()


def test_save_cas_advances_once_and_rejects_a_stale_writer(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'cas.db'}"
    ticket_id, snapshot = _seed(database_url)
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            updated = snapshot.model_copy(
                update={
                    "storage_revision": 1,
                    "updated_at": snapshot.updated_at + timedelta(seconds=1),
                }
            )
            assert repository.save_cas(updated, expected_storage_revision=0) == updated

            stale = updated.model_copy(
                update={
                    "storage_revision": 1,
                    "updated_at": updated.updated_at + timedelta(seconds=1),
                }
            )
            with pytest.raises(WorkflowRunConflictError, match="revision"):
                repository.save_cas(stale, expected_storage_revision=0)
            assert repository.get(ticket_id) == updated
    finally:
        engine.dispose()


def test_claim_consumes_exact_approval_and_is_irreversible(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'claim.db'}"
    ticket_id, snapshot = _seed(database_url)
    operation_id = uuid4()
    claimed = _claimed(snapshot, operation_id)
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            assert (
                repository.claim(
                    claimed,
                    expected_storage_revision=0,
                    operation_id=operation_id,
                )
                == claimed
            )
            operation = repository.get_operation(operation_id)
            assert operation is not None
            assert operation.approval_id == snapshot.approval_id
            assert operation.request_payload == snapshot.remediation_payload
            assert operation.payload_digest == snapshot.approval_payload_digest
            assert session.get(ApprovalRecord, snapshot.approval_id).status == "consumed"

            with pytest.raises(WorkflowRunClaimError):
                repository.claim(
                    claimed.model_copy(update={"write_claim_token": uuid4()}),
                    expected_storage_revision=0,
                    operation_id=uuid4(),
                )
            assert repository.get(ticket_id).write_claim_token == operation_id
    finally:
        engine.dispose()


def test_unapproved_claim_rolls_back_run_operation_and_approval(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'pending-claim.db'}"
    ticket_id, snapshot = _seed(database_url, approve=False)
    operation_id = uuid4()
    claimed = _claimed(snapshot, operation_id)
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            with pytest.raises(WorkflowRunClaimError, match="not current and approved"):
                repository.claim(
                    claimed,
                    expected_storage_revision=0,
                    operation_id=operation_id,
                )
            assert repository.get(ticket_id).write_state is WorkflowWriteState.NOT_CLAIMED
            assert repository.get_operation(operation_id) is None
            assert session.get(ApprovalRecord, snapshot.approval_id).status == "pending"
    finally:
        engine.dispose()


def test_claim_rejects_runtime_epoch_substitution_without_consuming(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'epoch-substitution.db'}"
    ticket_id, snapshot = _seed(database_url)
    operation_id = uuid4()
    substituted = _claimed(snapshot, operation_id).model_copy(update={"runtime_epoch": uuid4()})
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            with pytest.raises(WorkflowRunClaimError, match="exact frozen"):
                repository.claim(
                    substituted,
                    expected_storage_revision=0,
                    operation_id=operation_id,
                )
            assert repository.get(ticket_id).write_state is WorkflowWriteState.NOT_CLAIMED
            assert repository.get_operation(operation_id) is None
            assert session.get(ApprovalRecord, snapshot.approval_id).status == "approved"
    finally:
        engine.dispose()


def test_approval_has_only_one_remediation_operation(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'operation-unique.db'}"
    _, snapshot = _seed(database_url)
    operation_id = uuid4()
    claimed = _claimed(snapshot, operation_id)
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            repository.claim(
                claimed,
                expected_storage_revision=0,
                operation_id=operation_id,
            )
            original = repository.get_operation(operation_id)
            assert original is not None
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    RemediationOperationRecord(
                        id=uuid4(),
                        ticket_id=original.ticket_id,
                        approval_id=original.approval_id,
                        tool_name=original.tool_name,
                        request_payload=original.request_payload,
                        payload_digest=original.payload_digest,
                        runtime_epoch=original.runtime_epoch,
                        state_revision_before=original.state_revision_before,
                        outcome="claimed",
                        reconciliation_required=False,
                        started_at=original.started_at,
                        created_at=original.created_at,
                        updated_at=original.updated_at,
                    )
                )
                session.flush()
    finally:
        engine.dispose()


def test_operation_outcome_is_one_way_and_marks_reconciliation(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'operation-outcome.db'}"
    _, snapshot = _seed(database_url)
    operation_id = uuid4()
    tool_call_id = uuid4()
    claimed = _claimed(snapshot, operation_id)
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            repository.claim(
                claimed,
                expected_storage_revision=0,
                operation_id=operation_id,
            )
            completed_at = claimed.updated_at + timedelta(seconds=1)
            operation = repository.complete_operation(
                operation_id,
                outcome="indeterminate",
                completed_at=completed_at,
                tool_call_id=tool_call_id,
            )
            assert operation.outcome == "indeterminate"
            assert operation.reconciliation_required is True
            assert operation.completed_at == completed_at

            with pytest.raises(RemediationOperationConflictError, match="already terminal"):
                repository.complete_operation(
                    operation_id,
                    outcome="failed",
                    completed_at=completed_at + timedelta(seconds=1),
                )
    finally:
        engine.dispose()


def test_terminal_workflow_requires_matching_operation_outcome(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'terminal-operation.db'}"
    ticket_id, snapshot = _seed(database_url)
    operation_id = uuid4()
    tool_call_id = uuid4()
    claimed = _claimed(snapshot, operation_id)
    completed_at = claimed.updated_at + timedelta(seconds=1)
    terminal_view = claimed.view.model_copy(
        update={
            "status": TicketStatus.ESCALATED,
            "revision": claimed.workflow_revision + 1,
            "remediation_tool_call_id": tool_call_id,
        }
    )
    terminal = claimed.model_copy(
        update={
            "status": TicketStatus.ESCALATED,
            "workflow_revision": claimed.workflow_revision + 1,
            "storage_revision": claimed.storage_revision + 1,
            "view": terminal_view,
            "write_state": WorkflowWriteState.INDETERMINATE,
            "write_completed_at": completed_at,
            "remediation_tool_call_id": tool_call_id,
            "updated_at": completed_at,
        }
    )
    engine, factory = create_engine_and_session_factory(database_url)
    try:
        with session_scope(factory) as session:
            repository = SQLAlchemyWorkflowRunRepository(session)
            repository.claim(
                claimed,
                expected_storage_revision=0,
                operation_id=operation_id,
            )
            with pytest.raises(WorkflowRunConflictError, match="operation outcome"):
                repository.save_cas(terminal, expected_storage_revision=1)

            repository.complete_operation(
                operation_id,
                outcome="indeterminate",
                completed_at=completed_at,
                tool_call_id=tool_call_id,
            )
            assert repository.save_cas(terminal, expected_storage_revision=1) == terminal
            assert repository.get(ticket_id).write_state is WorkflowWriteState.INDETERMINATE
    finally:
        engine.dispose()
