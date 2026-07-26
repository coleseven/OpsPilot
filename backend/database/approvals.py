"""SQLAlchemy-backed approval storage for the approval gate."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.domain import ApprovalRecord as DomainApprovalRecord

from .models import ApprovalRecord


def _domain_record(record: ApprovalRecord) -> DomainApprovalRecord:
    return DomainApprovalRecord.model_validate(
        {
            "id": record.id,
            "ticket_id": record.ticket_id,
            "tool_name": record.tool_name,
            "payload_digest": record.payload_digest,
            "risk_level": record.risk_level,
            "required_level": record.required_level,
            "state_revision": record.state_revision,
            "requested_by": record.requested_by,
            "reason": record.reason,
            "status": record.status,
            "approved_by": record.approved_by,
            "approver_level": record.approver_level,
            "requested_at": record.requested_at,
            "decided_at": record.decided_at,
            "expires_at": record.expires_at,
            "consumed_at": record.consumed_at,
        }
    )


def _database_record(record: DomainApprovalRecord) -> ApprovalRecord:
    return ApprovalRecord(
        id=record.id,
        ticket_id=record.ticket_id,
        tool_name=record.tool_name,
        payload_digest=record.payload_digest,
        risk_level=record.risk_level.value,
        required_level=record.required_level.value,
        state_revision=record.state_revision,
        requested_by=record.requested_by,
        reason=record.reason,
        status=record.status.value,
        approved_by=record.approved_by,
        approver_level=record.approver_level.value if record.approver_level else None,
        requested_at=record.requested_at,
        decided_at=record.decided_at,
        expires_at=record.expires_at,
        consumed_at=record.consumed_at,
    )


class SQLAlchemyApprovalStore:
    """Transactional approval store with row locking on state transitions."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def save(self, record: DomainApprovalRecord) -> None:
        self.session.merge(_database_record(record))
        self.session.flush()

    def get(
        self,
        approval_id: UUID,
        *,
        for_update: bool = False,
    ) -> DomainApprovalRecord | None:
        statement = select(ApprovalRecord).where(ApprovalRecord.id == approval_id)
        if for_update:
            statement = statement.with_for_update()
        record = self.session.scalar(statement)
        return _domain_record(record) if record else None
