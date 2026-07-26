"""Durable, revision-ordered workflow-state snapshots."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import TicketStatus
from backend.workflow import WorkflowTransitionEvent

from .models import WorkflowStateRecord


class WorkflowStateConflictError(ValueError):
    """Raised when a workflow snapshot does not advance the durable revision."""


class WorkflowStateNotFoundError(LookupError):
    """Raised when a ticket has no durable workflow-state snapshot."""


class SQLAlchemyWorkflowStateRepository:
    """Append and read immutable workflow snapshots within a caller transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def initialize(
        self,
        *,
        ticket_id: UUID,
        status: TicketStatus,
        created_at: datetime,
    ) -> WorkflowStateRecord:
        """Persist the revision-zero state before transition events."""

        return self.append(
            WorkflowStateRecord(
                ticket_id=ticket_id,
                state=status.value,
                revision=0,
                payload={"initialized": True},
                created_at=created_at,
            )
        )

    def append(self, snapshot: WorkflowStateRecord) -> WorkflowStateRecord:
        """Append a snapshot whose non-negative revision advances its ticket."""

        if snapshot.revision < 0:
            raise WorkflowStateConflictError("workflow revision must be non-negative")
        try:
            TicketStatus(snapshot.state)
        except ValueError as exc:
            raise WorkflowStateConflictError(f"unknown workflow state: {snapshot.state}") from exc

        current_revision = self.session.scalar(
            select(WorkflowStateRecord.revision)
            .where(WorkflowStateRecord.ticket_id == snapshot.ticket_id)
            .order_by(WorkflowStateRecord.revision.desc())
            .limit(1)
        )
        expected_revision = 0 if current_revision is None else current_revision + 1
        if snapshot.revision != expected_revision:
            raise WorkflowStateConflictError(
                f"workflow revision {snapshot.revision} does not match expected "
                f"revision {expected_revision} for ticket {snapshot.ticket_id}"
            )

        try:
            # The savepoint contains a concurrent uniqueness race without
            # invalidating unrelated pending work in the outer transaction.
            with self.session.begin_nested():
                self.session.add(snapshot)
                self.session.flush()
        except IntegrityError as exc:
            raise WorkflowStateConflictError(
                f"workflow revision {snapshot.revision} conflicts for ticket {snapshot.ticket_id}"
            ) from exc
        return snapshot

    def append_event(self, event: WorkflowTransitionEvent) -> WorkflowStateRecord:
        """Convert and append one accepted state-machine transition."""

        return self.append(
            WorkflowStateRecord(
                ticket_id=event.ticket_id,
                state=event.new_status.value,
                revision=event.revision,
                payload={
                    "old_status": event.old_status.value,
                    "actor_id": event.actor.actor_id,
                    "actor_kind": event.actor.kind.value,
                    "reason": event.reason,
                },
                created_at=event.timestamp,
            )
        )

    def latest(self, ticket_id: UUID) -> WorkflowStateRecord:
        """Return the highest durable revision or raise a typed absence error."""

        statement = (
            select(WorkflowStateRecord)
            .where(WorkflowStateRecord.ticket_id == ticket_id)
            .order_by(WorkflowStateRecord.revision.desc())
            .limit(1)
        )
        snapshot = self.session.scalar(statement)
        if snapshot is None:
            raise WorkflowStateNotFoundError(f"no workflow state exists for ticket {ticket_id}")
        return snapshot

    def history(self, ticket_id: UUID) -> list[WorkflowStateRecord]:
        """Return all snapshots in deterministic ascending revision order."""

        statement = (
            select(WorkflowStateRecord)
            .where(WorkflowStateRecord.ticket_id == ticket_id)
            .order_by(WorkflowStateRecord.revision, WorkflowStateRecord.id)
        )
        return list(self.session.scalars(statement))
