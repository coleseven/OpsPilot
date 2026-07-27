"""Durable Phase 2 persistence models.

The generic SQLAlchemy ``Uuid`` and ``JSON`` types work on SQLite while compiling
to native UUID and JSONB types on PostgreSQL.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from .base import JSON_TYPE, Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Store timezone-aware values and restore SQLite's discarded UTC marker."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("datetime values must be timezone-aware")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class TicketRecord(Base):
    __tablename__ = "tickets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    requester: Mapped[str] = mapped_column(String(255))
    affected_asset_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)


class AssetRecord(Base):
    __tablename__ = "assets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    asset_type: Mapped[str] = mapped_column(String(40), index=True)
    ip_address: Mapped[str] = mapped_column(String(45))
    operating_system: Mapped[str] = mapped_column(String(255))
    owner: Mapped[str | None] = mapped_column(String(255), nullable=True)
    services: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)


class ApprovalRecord(Base):
    __tablename__ = "approvals"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    tool_name: Mapped[str] = mapped_column(String(100))
    payload_digest: Mapped[str] = mapped_column(String(64))
    risk_level: Mapped[str] = mapped_column(String(20))
    required_level: Mapped[str] = mapped_column(String(20))
    state_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), index=True)
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approver_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ToolCallRecord(Base):
    __tablename__ = "tool_calls"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    agent_role: Mapped[str] = mapped_column(String(40))
    actor_id: Mapped[str] = mapped_column(String(255))
    tool_name: Mapped[str] = mapped_column(String(100), index=True)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    duration_ms: Mapped[int] = mapped_column(Integer)
    state_changing: Mapped[bool]
    risk_level: Mapped[str] = mapped_column(String(20))
    required_approval: Mapped[str] = mapped_column(String(20))
    approval_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), index=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class WorkflowStateRecord(Base):
    __tablename__ = "workflow_states"
    __table_args__ = (UniqueConstraint("ticket_id", "revision"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(40), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class WorkflowRunRecord(Base):
    """Current durable workflow aggregate used for restart-safe rehydration."""

    __tablename__ = "workflow_runs"
    __table_args__ = (
        CheckConstraint(
            "context_schema_version = 1",
            name="ck_workflow_runs_context_schema_version",
        ),
        CheckConstraint(
            "workflow_revision >= 0",
            name="ck_workflow_runs_workflow_revision",
        ),
        CheckConstraint(
            "storage_revision >= 0",
            name="ck_workflow_runs_storage_revision",
        ),
        CheckConstraint(
            "fault_family IN "
            "('stale_dns_record', 'sql_service_stopped', 'disk_full', 'high_cpu', "
            "'dns_server_unreachable')",
            name="ck_workflow_runs_fault_family",
        ),
        CheckConstraint(
            "status IN "
            "('new', 'triaged', 'investigating', 'diagnosed', 'awaiting_approval', "
            "'approved', 'remediating', 'verifying', 'resolved', 'escalated', 'failed')",
            name="ck_workflow_runs_status",
        ),
        CheckConstraint(
            "write_state IN ('not_claimed', 'claimed', 'succeeded', 'failed', 'indeterminate')",
            name="ck_workflow_runs_write_state",
        ),
        UniqueConstraint("approval_id", name="uq_workflow_runs_approval_id"),
    )

    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"),
        primary_key=True,
    )
    context_schema_version: Mapped[int] = mapped_column(Integer, default=1)
    fault_family: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(40), index=True)
    workflow_revision: Mapped[int] = mapped_column(Integer)
    storage_revision: Mapped[int] = mapped_column(Integer)
    runtime_epoch: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    view: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    remediation_tool_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    remediation_payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_TYPE,
        nullable=True,
    )
    approval_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_payload_digest: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    approval_risk_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    approval_required_level: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )
    approval_state_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    strategy_state: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    write_state: Mapped[str] = mapped_column(
        String(20),
        default="not_claimed",
        index=True,
    )
    write_claim_token: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        unique=True,
    )
    write_claimed_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
    write_completed_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
    remediation_state_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    remediation_tool_call_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tool_calls.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class RemediationOperationRecord(Base):
    """Irreversible dispatch claim and reconciliation state for one approval."""

    __tablename__ = "remediation_operations"
    __table_args__ = (
        CheckConstraint(
            "state_revision_before >= 0",
            name="ck_remediation_operations_revision_before",
        ),
        CheckConstraint(
            "state_revision_after IS NULL OR state_revision_after >= 0",
            name="ck_remediation_operations_revision_after",
        ),
        CheckConstraint(
            "outcome IN ('claimed', 'succeeded', 'failed', 'indeterminate')",
            name="ck_remediation_operations_outcome",
        ),
        CheckConstraint(
            "(outcome = 'claimed' AND completed_at IS NULL "
            "AND state_revision_after IS NULL AND tool_call_id IS NULL) "
            "OR (outcome <> 'claimed' AND completed_at IS NOT NULL)",
            name="ck_remediation_operations_completion",
        ),
        CheckConstraint(
            "outcome <> 'succeeded' "
            "OR (state_revision_after IS NOT NULL AND tool_call_id IS NOT NULL)",
            name="ck_remediation_operations_success",
        ),
        CheckConstraint(
            "(outcome = 'indeterminate' AND reconciliation_required) "
            "OR (outcome <> 'indeterminate' AND NOT reconciliation_required)",
            name="ck_remediation_operations_reconciliation",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflow_runs.ticket_id", ondelete="CASCADE"),
        index=True,
    )
    approval_id: Mapped[UUID] = mapped_column(
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        unique=True,
        index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(100))
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    payload_digest: Mapped[str] = mapped_column(String(64))
    runtime_epoch: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    state_revision_before: Mapped[int] = mapped_column(Integer)
    state_revision_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), default="claimed", index=True)
    reconciliation_required: Mapped[bool] = mapped_column(Boolean, default=False)
    tool_call_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tool_calls.id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class SimulatorStateRecord(Base):
    """Singleton durable simulator snapshot and stable runtime epoch."""

    __tablename__ = "simulator_states"
    __table_args__ = (
        CheckConstraint(
            "schema_version = 1",
            name="ck_simulator_states_schema_version",
        ),
        CheckConstraint(
            "state_revision >= 0",
            name="ck_simulator_states_revision",
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    runtime_epoch: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), unique=True)
    state_revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AuditEventRecord(Base):
    __tablename__ = "audit_events"

    # An integer insertion key gives durable ordering even when timestamps collide.
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, unique=True, default=uuid4)
    ticket_id: Mapped[UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    actor_id: Mapped[str] = mapped_column(String(255))
    outcome: Mapped[str] = mapped_column(String(20), index=True)
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)
