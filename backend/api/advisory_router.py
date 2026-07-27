"""Optional read-only model advisory endpoint for completed investigations."""

from __future__ import annotations

from typing import Annotated, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.api.approval_router import get_authenticated_approver
from backend.api.approval_schemas import ApproverIdentity
from backend.api.deps import get_ticket_repo
from backend.api.repository import TicketRepository
from backend.api.workflow_router import get_workflow_service
from backend.api.workflow_schemas import WorkflowCommandRequest
from backend.models import FaultFamily, Ticket
from backend.providers import (
    AdvisoryBusyError,
    StructuredGenerationResult,
    WorkflowAdvisory,
    WorkflowAdvisoryService,
)
from backend.workflow import WorkflowRun, WorkflowRunNotFoundError

advisory_router = APIRouter(prefix="/api/workflows", tags=["model-advisory"])


class WorkflowReader(Protocol):
    def get(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun: ...


def get_advisory_service(request: Request) -> WorkflowAdvisoryService:
    service = getattr(request.app.state, "workflow_advisory_service", None)
    if not isinstance(service, WorkflowAdvisoryService):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "model_advisory_unavailable",
                "message": (
                    "Optional model advisory is disabled; deterministic workflows remain available"
                ),
            },
        )
    return service


@advisory_router.post(
    "/{ticket_id}/advisory",
    response_model=StructuredGenerationResult[WorkflowAdvisory],
)
async def assess_workflow(
    ticket_id: UUID,
    payload: WorkflowCommandRequest,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
    workflow: Annotated[WorkflowReader, Depends(get_workflow_service)],
    approver: Annotated[ApproverIdentity, Depends(get_authenticated_approver)],
    advisory: Annotated[WorkflowAdvisoryService, Depends(get_advisory_service)],
) -> StructuredGenerationResult[WorkflowAdvisory]:
    """Return non-authoritative model advice without exposing any tool authority."""

    del payload, approver
    ticket: Ticket | None = repo.get(ticket_id)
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
    try:
        return await advisory.assess(ticket, run)
    except AdvisoryBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "model_advisory_busy",
                "message": str(exc),
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "model_advisory_not_ready",
                "message": str(exc),
            },
        ) from exc
