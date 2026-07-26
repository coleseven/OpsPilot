"""Focused workflow snapshot persistence tests."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import TicketRecord, WorkflowStateRecord
from backend.database.session import (
    SessionFactory,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from backend.database.workflow import (
    SQLAlchemyWorkflowStateRepository,
    WorkflowStateConflictError,
    WorkflowStateNotFoundError,
)
from backend.models import TicketStatus
from backend.workflow import (
    WorkflowActor,
    WorkflowActorKind,
    WorkflowTransitionEvent,
)


@pytest.fixture
def database(tmp_path: Path) -> Iterator[SessionFactory]:
    engine, factory = create_engine_and_session_factory(
        f"sqlite:///{tmp_path / 'workflow-test.db'}"
    )
    create_all(engine)
    try:
        yield factory
    finally:
        engine.dispose()


def add_ticket(session: Session, ticket_id: UUID) -> None:
    session.add(
        TicketRecord(
            id=ticket_id,
            title="Workflow persistence",
            description="Exercise revisioned state history.",
            requester="test@example.test",
            status="new",
        )
    )
    session.flush()


def snapshot(
    ticket_id: UUID,
    revision: int,
    state: str,
) -> WorkflowStateRecord:
    return WorkflowStateRecord(
        id=uuid4(),
        ticket_id=ticket_id,
        state=state,
        revision=revision,
        payload={"revision": revision},
    )


def test_append_latest_and_history_round_trip(database: SessionFactory) -> None:
    ticket_id = uuid4()
    with session_scope(database) as session:
        add_ticket(session, ticket_id)
        repository = SQLAlchemyWorkflowStateRepository(session)
        repository.initialize(
            ticket_id=ticket_id,
            status=TicketStatus.NEW,
            created_at=datetime(2026, 7, 26, 16, 0, tzinfo=UTC),
        )
        repository.append(snapshot(ticket_id, 1, "triaged"))
        repository.append(snapshot(ticket_id, 2, "investigating"))

    with session_scope(database) as session:
        repository = SQLAlchemyWorkflowStateRepository(session)
        assert repository.latest(ticket_id).revision == 2
        history = repository.history(ticket_id)
        assert [item.revision for item in history] == [0, 1, 2]
        assert [item.state for item in history] == ["new", "triaged", "investigating"]
        assert all(item.created_at.tzinfo is not None for item in history)


def test_unknown_workflow_state_is_rejected(database: SessionFactory) -> None:
    ticket_id = uuid4()
    with session_scope(database) as session:
        add_ticket(session, ticket_id)
        with pytest.raises(WorkflowStateConflictError, match="unknown workflow state"):
            SQLAlchemyWorkflowStateRepository(session).append(snapshot(ticket_id, 0, "invented"))


@pytest.mark.parametrize("revision", [-1, 0])
def test_non_advancing_revision_has_typed_conflict(
    database: SessionFactory,
    revision: int,
) -> None:
    ticket_id = uuid4()
    with session_scope(database) as session:
        add_ticket(session, ticket_id)
        repository = SQLAlchemyWorkflowStateRepository(session)
        repository.append(snapshot(ticket_id, 0, "new"))

        with pytest.raises(WorkflowStateConflictError):
            repository.append(snapshot(ticket_id, revision, "triaged"))

        repository.append(snapshot(ticket_id, 1, "triaged"))

    with session_scope(database) as session:
        revisions = [
            item.revision for item in SQLAlchemyWorkflowStateRepository(session).history(ticket_id)
        ]
        assert revisions == [0, 1]


@pytest.mark.parametrize("revision", [1, 3])
def test_initial_or_later_revision_gap_has_typed_conflict(
    database: SessionFactory,
    revision: int,
) -> None:
    ticket_id = uuid4()
    with session_scope(database) as session:
        add_ticket(session, ticket_id)
        repository = SQLAlchemyWorkflowStateRepository(session)
        if revision == 3:
            repository.append(snapshot(ticket_id, 0, "new"))
        with pytest.raises(WorkflowStateConflictError, match="expected revision"):
            repository.append(snapshot(ticket_id, revision, "investigating"))


def test_append_event_converts_state_machine_transition(database: SessionFactory) -> None:
    ticket_id = uuid4()
    timestamp = datetime(2026, 7, 26, 17, 0, tzinfo=UTC)
    event = WorkflowTransitionEvent(
        ticket_id=ticket_id,
        old_status=TicketStatus.NEW,
        new_status=TicketStatus.TRIAGED,
        actor=WorkflowActor("triage-agent", WorkflowActorKind.TRIAGE),
        reason="Classification complete",
        revision=1,
        timestamp=timestamp,
    )

    with session_scope(database) as session:
        add_ticket(session, ticket_id)
        repository = SQLAlchemyWorkflowStateRepository(session)
        repository.append(snapshot(ticket_id, 0, TicketStatus.NEW.value))
        persisted = repository.append_event(event)

        assert persisted.state == TicketStatus.TRIAGED.value
        assert persisted.created_at == timestamp
        assert persisted.payload == {
            "old_status": TicketStatus.NEW.value,
            "actor_id": "triage-agent",
            "actor_kind": WorkflowActorKind.TRIAGE.value,
            "reason": "Classification complete",
        }

    with session_scope(database) as session:
        restored = SQLAlchemyWorkflowStateRepository(session).latest(ticket_id)
        assert restored.revision == event.revision
        assert restored.payload["reason"] == event.reason


def test_database_conflict_does_not_poison_outer_transaction(
    database: SessionFactory,
) -> None:
    first_ticket_id = uuid4()
    second_ticket_id = uuid4()
    duplicate_id = uuid4()

    with session_scope(database) as session:
        add_ticket(session, first_ticket_id)
        add_ticket(session, second_ticket_id)
        repository = SQLAlchemyWorkflowStateRepository(session)
        repository.append(
            WorkflowStateRecord(
                id=duplicate_id,
                ticket_id=first_ticket_id,
                state="new",
                revision=0,
                payload={},
            )
        )

        with pytest.raises(WorkflowStateConflictError):
            repository.append(
                WorkflowStateRecord(
                    id=duplicate_id,
                    ticket_id=second_ticket_id,
                    state="new",
                    revision=0,
                    payload={},
                )
            )

        repository.append(snapshot(second_ticket_id, 0, "new"))

    with session_scope(database) as session:
        records = list(
            session.scalars(select(WorkflowStateRecord).order_by(WorkflowStateRecord.ticket_id))
        )
        assert len(records) == 2
        assert {record.ticket_id for record in records} == {
            first_ticket_id,
            second_ticket_id,
        }


def test_latest_missing_raises_typed_not_found_and_history_is_empty(
    database: SessionFactory,
) -> None:
    ticket_id = uuid4()
    with session_scope(database) as session:
        repository = SQLAlchemyWorkflowStateRepository(session)
        with pytest.raises(WorkflowStateNotFoundError, match=str(ticket_id)):
            repository.latest(ticket_id)
        assert repository.history(ticket_id) == []
