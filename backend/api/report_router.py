"""Read-only HTTP boundary for validated final incident reports."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.approval_router import get_approval_gate
from backend.api.deps import get_ticket_repo
from backend.api.repository import TicketRepository
from backend.api.workflow_router import (
    WorkflowAuditSource,
    WorkflowOperationSource,
    WorkflowService,
    WorkflowToolAuditSource,
    get_tool_audit,
    get_workflow_audit,
    get_workflow_service,
)
from backend.models import TicketStatus
from backend.reporting import (
    IncidentReport,
    IncidentReportIntegrityError,
    assemble_incident_report,
)
from backend.tools import ApprovalGate
from backend.tools.exceptions import ApprovalNotFoundError
from backend.workflow import WorkflowRunNotFoundError

report_router = APIRouter(prefix="/api/workflows", tags=["reports"])


@report_router.get("/{ticket_id}/report", response_model=IncidentReport)
def get_incident_report(
    ticket_id: UUID,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
    workflow: Annotated[WorkflowService, Depends(get_workflow_service)],
    workflow_audit: Annotated[WorkflowAuditSource, Depends(get_workflow_audit)],
    tool_audit: Annotated[WorkflowToolAuditSource, Depends(get_tool_audit)],
    approval_gate: Annotated[ApprovalGate, Depends(get_approval_gate)],
) -> IncidentReport:
    """Return a final report only when all validated source artifacts agree."""

    ticket = repo.get(ticket_id)
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ticket_not_found",
                "message": f"Ticket '{ticket_id}' was not found",
            },
        )
    try:
        run = workflow.get(ticket_id)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "workflow_not_found",
                "message": f"Workflow for ticket '{ticket_id}' was not found",
            },
        ) from exc

    approval = None
    if run.approval_id is not None:
        try:
            approval = approval_gate.get(run.approval_id)
        except ApprovalNotFoundError as exc:
            raise _integrity_error("workflow approval artifact is unavailable") from exc

    transitions = workflow_audit.transition_events(ticket_id)
    tool_calls = tool_audit.tool_calls(ticket_id)
    try:
        durable_context = (
            workflow.durable_report_context(ticket_id)
            if isinstance(workflow, WorkflowOperationSource)
            else None
        )
    except (TypeError, ValueError) as exc:
        raise _integrity_error("durable operation claim is invalid") from exc
    try:
        return assemble_incident_report(
            ticket=ticket,
            run=run,
            approval=approval,
            transitions=transitions,
            tool_calls=tool_calls,
            generated_at=datetime.now(UTC),
            durable_context=durable_context,
        )
    except IncidentReportIntegrityError as exc:
        if run.status not in {TicketStatus.RESOLVED, TicketStatus.ESCALATED, TicketStatus.FAILED}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "incident_report_not_ready",
                    "message": "Final incident report is unavailable until the workflow terminates",
                },
            ) from exc
        raise _integrity_error(str(exc)) from exc


def _integrity_error(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "incident_report_integrity_error",
            "message": message,
        },
    )
