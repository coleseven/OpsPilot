"""Negative tests for durable workflow and remediation claim boundaries."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from backend.database import (
    RemediationOperationRecord,
    SessionFactory,
    SQLAlchemyApprovalStore,
    SQLAlchemyTicketRepository,
    SQLAlchemyWorkflowRunRepository,
    WorkflowRunClaimError,
    WorkflowRunConflictError,
    WorkflowRunRecord,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.database.models import ApprovalRecord as ApprovalRecordRow
from backend.models import (
    ApprovalLevel,
    ApprovalRecord,
    ApprovalStatus,
    FaultFamily,
    RemediationPlan,
    RiskLevel,
    Ticket,
    TicketStatus,
)
from backend.models.base import JsonObject
from backend.tools import payload_digest
from backend.workflow import (
    DurableWorkflowRun,
    WorkflowApprovalRequest,
    WorkflowRun,
    WorkflowRuntimeEpochMismatchError,
    WorkflowWriteState,
    build_durable_workflow_run,
    require_runtime_epoch,
)

NOW = datetime(2026, 7, 28, 15, 0, tzinfo=UTC)
CLAIMED_AT = NOW + timedelta(seconds=1)
LATER = NOW + timedelta(seconds=2)
RUNTIME_EPOCH = UUID("30000000-0000-4000-8000-000000000010")
TICKET_ID = UUID("20000000-0000-4000-8000-000000000010")
APPROVAL_ID = UUID("50000000-0000-4000-8000-000000000010")
SQL_ASSET_ID = UUID("10000000-0000-4000-8000-000000000005")
EVIDENCE_ID = UUID("40000000-0000-4000-8000-000000000010")
SQL_PAYLOAD: JsonObject = {
    "asset_id": str(SQL_ASSET_ID),
    "service_name": "mssqlserver",
}


@pytest.fixture
def database(tmp_path: Path) -> Iterator[SessionFactory]:
    engine, factory = create_engine_and_session_factory(
        f"sqlite:///{tmp_path / 'workflow-durability-security.db'}"
    )
    create_all(engine)
    try:
        yield factory
    finally:
        engine.dispose()


def _ticket() -> Ticket:
    return Ticket(
        id=TICKET_ID,
        title="SQL service unavailable",
        description="The production SQL service is stopped.",
        requester="security-test@example.test",
        affected_asset_id=SQL_ASSET_ID,
        status=TicketStatus.AWAITING_APPROVAL,
        created_at=NOW,
    )


def _approval() -> ApprovalRecord:
    return ApprovalRecord(
        id=APPROVAL_ID,
        ticket_id=TICKET_ID,
        tool_name="restart_service",
        payload_digest=payload_digest(SQL_PAYLOAD),
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
        state_revision=2,
        requested_by="remediation-agent",
        reason="Restart the exact stopped SQL service.",
        status=ApprovalStatus.APPROVED,
        approved_by="operator@example.test",
        approver_level=ApprovalLevel.OPERATOR,
        requested_at=NOW,
        decided_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )


def _awaiting_snapshot() -> DurableWorkflowRun:
    approval_request = WorkflowApprovalRequest(
        tool_name="restart_service",
        payload=SQL_PAYLOAD,
        payload_digest=payload_digest(SQL_PAYLOAD),
        state_revision=2,
        risk_level=RiskLevel.MEDIUM,
        required_level=ApprovalLevel.OPERATOR,
    )
    view = WorkflowRun(
        ticket_id=TICKET_ID,
        fault_family=FaultFamily.SQL_SERVICE_STOPPED,
        status=TicketStatus.AWAITING_APPROVAL,
        revision=4,
        remediation_plan=RemediationPlan(
            action="Restart the stopped SQL service",
            target_asset_id=SQL_ASSET_ID,
            tool_name="restart_service",
            risk_level=RiskLevel.MEDIUM,
            expected_result="SQL service reports running",
            rollback_plan="Escalate if the service fails to restart",
            evidence_ids=[EVIDENCE_ID],
        ),
        approval_id=APPROVAL_ID,
        approval_request=approval_request,
    )
    return build_durable_workflow_run(
        view,
        runtime_epoch=RUNTIME_EPOCH,
        remediation_tool_name="restart_service",
        remediation_payload=SQL_PAYLOAD,
        created_at=NOW,
        updated_at=NOW,
    )


def _claimed_snapshot(
    awaiting: DurableWorkflowRun,
    operation_id: UUID,
) -> DurableWorkflowRun:
    claimed_view = awaiting.view.model_copy(
        update={
            "status": TicketStatus.REMEDIATING,
            "revision": awaiting.workflow_revision + 2,
        },
        deep=True,
    )
    return build_durable_workflow_run(
        claimed_view,
        runtime_epoch=awaiting.runtime_epoch,
        storage_revision=awaiting.storage_revision + 1,
        remediation_tool_name=awaiting.remediation_tool_name,
        remediation_payload=awaiting.remediation_payload,
        strategy_state=awaiting.strategy_state,
        write_state=WorkflowWriteState.CLAIMED,
        write_claim_token=operation_id,
        write_claimed_at=CLAIMED_AT,
        created_at=awaiting.created_at,
        updated_at=CLAIMED_AT,
    )


def _next_unclaimed_snapshot(
    snapshot: DurableWorkflowRun,
    *,
    storage_revision: int,
) -> DurableWorkflowRun:
    raw = snapshot.model_dump(mode="python")
    raw["storage_revision"] = storage_revision
    raw["updated_at"] = LATER
    return DurableWorkflowRun.model_validate(raw)


def _seed(database: SessionFactory) -> DurableWorkflowRun:
    snapshot = _awaiting_snapshot()
    with session_scope(database) as session:
        SQLAlchemyTicketRepository(session).create(_ticket())
        SQLAlchemyApprovalStore(session).save(_approval())
        SQLAlchemyWorkflowRunRepository(session).create(snapshot)
    return snapshot


@pytest.mark.parametrize(
    ("field", "corrupt_value"),
    (
        ("ticket_id", uuid4()),
        ("status", TicketStatus.DIAGNOSED),
        ("workflow_revision", 5),
        ("approval_id", uuid4()),
    ),
)
def test_contract_rejects_corrupt_row_view_mismatch(
    field: str,
    corrupt_value: object,
) -> None:
    raw = _awaiting_snapshot().model_dump(mode="python")
    raw[field] = corrupt_value

    with pytest.raises(ValidationError, match="does not match"):
        DurableWorkflowRun.model_validate(raw)


def test_repository_fails_closed_when_stored_row_and_view_disagree(
    database: SessionFactory,
) -> None:
    _seed(database)
    with session_scope(database) as session:
        record = session.get(WorkflowRunRecord, TICKET_ID)
        assert record is not None
        record.status = TicketStatus.DIAGNOSED.value

    with (
        session_scope(database) as session,
        pytest.raises(ValidationError, match="status does not match"),
    ):
        SQLAlchemyWorkflowRunRepository(session).get(TICKET_ID)


@pytest.mark.parametrize(
    ("field", "corrupt_value", "message"),
    (
        (
            "remediation_payload",
            {"asset_id": str(SQL_ASSET_ID), "service_name": "sqlagent"},
            "payload",
        ),
        ("approval_payload_digest", "0" * 64, "digest"),
    ),
)
def test_exact_payload_and_digest_mismatch_are_rejected(
    field: str,
    corrupt_value: object,
    message: str,
) -> None:
    raw = _awaiting_snapshot().model_dump(mode="python")
    raw[field] = corrupt_value

    with pytest.raises(ValidationError, match=message):
        DurableWorkflowRun.model_validate(raw)


def test_runtime_epoch_mismatch_prevents_executable_rehydration() -> None:
    snapshot = _awaiting_snapshot()
    require_runtime_epoch(snapshot, RUNTIME_EPOCH)

    with pytest.raises(WorkflowRuntimeEpochMismatchError, match="current epoch"):
        require_runtime_epoch(snapshot, uuid4())

    assert snapshot.runtime_epoch == RUNTIME_EPOCH
    assert snapshot.write_state is WorkflowWriteState.NOT_CLAIMED


@pytest.mark.parametrize(
    ("field", "forged_value"),
    (
        ("runtime_epoch", uuid4()),
        ("approval_id", uuid4()),
        ("approval_payload_digest", "0" * 64),
    ),
)
def test_claim_revalidates_copied_or_forged_aggregate(
    database: SessionFactory,
    field: str,
    forged_value: object,
) -> None:
    awaiting = _seed(database)
    operation_id = uuid4()
    valid_claim = _claimed_snapshot(awaiting, operation_id)

    # Pydantic model_copy is deliberately capable of making an unvalidated
    # trusted-model copy. The persistence boundary must not trust that type tag.
    forged_claim = valid_claim.model_copy(update={field: forged_value}, deep=True)
    with session_scope(database) as session:
        repository = SQLAlchemyWorkflowRunRepository(session)
        with pytest.raises(WorkflowRunClaimError):
            repository.claim(
                forged_claim,
                expected_storage_revision=0,
                operation_id=operation_id,
            )

        persisted = repository.get(TICKET_ID)
        assert persisted.write_state is WorkflowWriteState.NOT_CLAIMED
        assert repository.get_operation(operation_id) is None


def test_unique_approval_operation_blocks_duplicate_after_row_corruption(
    database: SessionFactory,
) -> None:
    awaiting = _seed(database)
    first_operation_id = uuid4()
    first_claim = _claimed_snapshot(awaiting, first_operation_id)
    with session_scope(database) as session:
        SQLAlchemyWorkflowRunRepository(session).claim(
            first_claim,
            expected_storage_revision=0,
            operation_id=first_operation_id,
        )

    # Simulate storage corruption outside the repository. The operation ledger
    # must remain a second, independent defense against redispatch.
    with session_scope(database) as session:
        record = session.get(WorkflowRunRecord, TICKET_ID)
        approval = session.get(ApprovalRecordRow, APPROVAL_ID)
        assert record is not None
        assert approval is not None
        record.status = awaiting.status.value
        record.workflow_revision = awaiting.workflow_revision
        record.storage_revision = awaiting.storage_revision
        record.view = awaiting.view.model_dump(mode="json")
        record.write_state = WorkflowWriteState.NOT_CLAIMED.value
        record.write_claim_token = None
        record.write_claimed_at = None
        record.updated_at = NOW
        approval.status = ApprovalStatus.APPROVED.value
        approval.consumed_at = None

    second_operation_id = uuid4()
    second_claim = _claimed_snapshot(awaiting, second_operation_id)
    with session_scope(database) as session:
        repository = SQLAlchemyWorkflowRunRepository(session)
        with pytest.raises(WorkflowRunClaimError, match="already has"):
            repository.claim(
                second_claim,
                expected_storage_revision=0,
                operation_id=second_operation_id,
            )

        operations = list(session.scalars(select(RemediationOperationRecord)))
        assert [operation.id for operation in operations] == [first_operation_id]


def test_stale_storage_revision_loses_two_session_sqlite_cas(
    database: SessionFactory,
) -> None:
    _seed(database)
    first_session = database()
    second_session = database()
    try:
        first_current = SQLAlchemyWorkflowRunRepository(first_session).get(TICKET_ID)
        second_current = SQLAlchemyWorkflowRunRepository(second_session).get(TICKET_ID)
        first_candidate = _next_unclaimed_snapshot(first_current, storage_revision=1)
        second_candidate = _next_unclaimed_snapshot(second_current, storage_revision=1)

        # Release SQLite's read transaction while retaining the independently
        # loaded domain snapshot used by the losing writer.
        second_session.rollback()
        SQLAlchemyWorkflowRunRepository(first_session).save_cas(
            first_candidate,
            expected_storage_revision=0,
        )
        first_session.commit()

        with pytest.raises(WorkflowRunConflictError, match="storage revision"):
            SQLAlchemyWorkflowRunRepository(second_session).save_cas(
                second_candidate,
                expected_storage_revision=0,
            )
        second_session.rollback()
    finally:
        first_session.close()
        second_session.close()

    with session_scope(database) as session:
        persisted = SQLAlchemyWorkflowRunRepository(session).get(TICKET_ID)
        assert persisted.storage_revision == 1


def test_claimed_state_cannot_return_to_not_claimed(
    database: SessionFactory,
) -> None:
    awaiting = _seed(database)
    operation_id = uuid4()
    claimed = _claimed_snapshot(awaiting, operation_id)
    with session_scope(database) as session:
        SQLAlchemyWorkflowRunRepository(session).claim(
            claimed,
            expected_storage_revision=0,
            operation_id=operation_id,
        )

    rollback_candidate = _next_unclaimed_snapshot(awaiting, storage_revision=2)
    with session_scope(database) as session:
        repository = SQLAlchemyWorkflowRunRepository(session)
        with pytest.raises(WorkflowRunConflictError, match="write claim"):
            repository.save_cas(
                rollback_candidate,
                expected_storage_revision=1,
            )

        persisted = repository.get(TICKET_ID)
        assert persisted.write_state is WorkflowWriteState.CLAIMED
        assert persisted.write_claim_token == operation_id
        assert persisted.status is TicketStatus.REMEDIATING
        assert repository.get_operation(operation_id) is not None
