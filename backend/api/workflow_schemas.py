"""Strict API contracts for the deterministic stale-DNS workflow."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from backend.models import (
    EvidenceRecord,
    TicketStatus,
    ToolCallRecord,
)
from backend.models.base import ContractModel
from backend.workflow import WorkflowActorKind, WorkflowRun


class WorkflowCommandRequest(ContractModel):
    """An intentionally empty command body.

    Workflow actions derive their ticket, tool, and approval scope from trusted
    server-side state. Rejecting extra fields prevents callers from substituting
    an approval or remediation payload.
    """


class WorkflowRunResponse(WorkflowRun):
    """Current immutable view returned to the UI."""


class WorkflowTransitionResponse(ContractModel):
    """Public representation of one accepted workflow state transition."""

    ticket_id: UUID
    old_status: TicketStatus
    new_status: TicketStatus
    actor_id: str
    actor_kind: WorkflowActorKind
    reason: str
    revision: int
    timestamp: datetime


class WorkflowAuditResponse(ContractModel):
    """Read-only evidence, state transitions, and tool calls for one run."""

    ticket_id: UUID
    evidence: list[EvidenceRecord]
    transitions: list[WorkflowTransitionResponse]
    tool_calls: list[ToolCallRecord]
