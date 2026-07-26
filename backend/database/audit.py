"""Durable adapter for the tool gateway's audit-sink contract."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models.domain import ToolCallRecord as DomainToolCallRecord

from .models import ToolCallRecord


class SQLAlchemyToolCallAuditSink:
    """Persist every gateway outcome in the caller's current transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def append(self, record: DomainToolCallRecord) -> None:
        self.session.add(
            ToolCallRecord(
                id=record.id,
                ticket_id=record.ticket_id,
                agent_role=record.agent_role.value,
                actor_id=record.actor_id,
                tool_name=record.tool_name,
                request_payload=record.request_payload,
                response_payload=record.response_payload,
                duration_ms=record.duration_ms,
                state_changing=record.state_changing,
                risk_level=record.risk_level.value,
                required_approval=record.required_approval.value,
                approval_id=record.approval_id,
                approved_by=record.approved_by,
                outcome=record.outcome.value,
                error_code=record.error_code,
                error_message=record.error_message,
                created_at=record.created_at,
            )
        )
        self.session.flush()
