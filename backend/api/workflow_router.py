"""HTTP boundary for the deterministic stale-DNS workflow."""

from __future__ import annotations

from collections import defaultdict
from threading import RLock
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.api.deps import get_ticket_repo
from backend.api.repository import TicketRepository
from backend.api.workflow_schemas import (
    WorkflowAuditResponse,
    WorkflowCommandRequest,
    WorkflowRunResponse,
    WorkflowTransitionResponse,
)
from backend.models import ToolCallRecord
from backend.tools import InMemoryAuditSink
from backend.workflow import (
    StaleDnsWorkflow,
    UnsupportedWorkflowError,
    WorkflowNotReadyError,
    WorkflowRunNotFoundError,
    WorkflowTransitionEvent,
)

workflow_router = APIRouter(prefix="/api/workflows/stale-dns", tags=["workflows"])


class InMemoryWorkflowAudit:
    """Thread-safe transition journal for local UI and deterministic tests."""

    def __init__(self) -> None:
        self._events: dict[UUID, list[WorkflowTransitionEvent]] = defaultdict(list)
        self._lock = RLock()

    def append(self, event: WorkflowTransitionEvent) -> None:
        with self._lock:
            self._events[event.ticket_id].append(event)

    def transitions(self, ticket_id: UUID) -> list[WorkflowTransitionResponse]:
        with self._lock:
            return [
                WorkflowTransitionResponse(
                    ticket_id=event.ticket_id,
                    old_status=event.old_status,
                    new_status=event.new_status,
                    actor_id=event.actor.actor_id,
                    actor_kind=event.actor.kind,
                    reason=event.reason,
                    revision=event.revision,
                    timestamp=event.timestamp,
                )
                for event in self._events.get(ticket_id, ())
            ]


def get_stale_dns_workflow(request: Request) -> StaleDnsWorkflow:
    workflow = getattr(request.app.state, "stale_dns_workflow", None)
    if not isinstance(workflow, StaleDnsWorkflow):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "workflow_unavailable",
                "message": "The deterministic workflow service is unavailable",
            },
        )
    return workflow


def get_workflow_audit(request: Request) -> InMemoryWorkflowAudit:
    audit = getattr(request.app.state, "workflow_audit", None)
    if not isinstance(audit, InMemoryWorkflowAudit):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "workflow_audit_unavailable",
                "message": "The workflow audit service is unavailable",
            },
        )
    return audit


def get_tool_audit(request: Request) -> InMemoryAuditSink:
    audit = getattr(request.app.state, "workflow_tool_audit", None)
    if not isinstance(audit, InMemoryAuditSink):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "workflow_audit_unavailable",
                "message": "The workflow tool audit service is unavailable",
            },
        )
    return audit


@workflow_router.post(
    "/{ticket_id}/prepare",
    response_model=WorkflowRunResponse,
)
async def prepare_workflow(
    ticket_id: UUID,
    payload: WorkflowCommandRequest,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
    workflow: Annotated[StaleDnsWorkflow, Depends(get_stale_dns_workflow)],
) -> WorkflowRunResponse:
    """Run bounded diagnostics and stop at the exact human approval gate."""

    del payload
    ticket = repo.get(ticket_id)
    if ticket is None:
        raise _ticket_not_found(ticket_id)
    try:
        result = await workflow.prepare(ticket)
    except (UnsupportedWorkflowError, WorkflowNotReadyError) as exc:
        raise _workflow_conflict(str(exc)) from exc
    return WorkflowRunResponse.model_validate(result.model_dump())


@workflow_router.get(
    "/{ticket_id}",
    response_model=WorkflowRunResponse,
)
def get_workflow(
    ticket_id: UUID,
    workflow: Annotated[StaleDnsWorkflow, Depends(get_stale_dns_workflow)],
) -> WorkflowRunResponse:
    """Return the current workflow view without changing state."""

    try:
        return WorkflowRunResponse.model_validate(workflow.get(ticket_id).model_dump())
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc


@workflow_router.post(
    "/{ticket_id}/complete",
    response_model=WorkflowRunResponse,
)
async def complete_workflow(
    ticket_id: UUID,
    payload: WorkflowCommandRequest,
    workflow: Annotated[StaleDnsWorkflow, Depends(get_stale_dns_workflow)],
) -> WorkflowRunResponse:
    """Execute only the action already authorized by the exact approval gate."""

    del payload
    try:
        result = await workflow.complete(ticket_id)
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc
    except WorkflowNotReadyError as exc:
        raise _workflow_conflict(str(exc)) from exc
    return WorkflowRunResponse.model_validate(result.model_dump())


@workflow_router.get(
    "/{ticket_id}/audit",
    response_model=WorkflowAuditResponse,
)
def get_workflow_audit_view(
    ticket_id: UUID,
    workflow: Annotated[StaleDnsWorkflow, Depends(get_stale_dns_workflow)],
    workflow_audit: Annotated[InMemoryWorkflowAudit, Depends(get_workflow_audit)],
    tool_audit: Annotated[InMemoryAuditSink, Depends(get_tool_audit)],
) -> WorkflowAuditResponse:
    """Return defensive copies of evidence, transitions, and tool-call records."""

    try:
        run = workflow.get(ticket_id)
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc
    tool_calls: list[ToolCallRecord] = [
        record for record in tool_audit.records() if record.ticket_id == ticket_id
    ]
    return WorkflowAuditResponse(
        ticket_id=ticket_id,
        evidence=run.evidence,
        transitions=workflow_audit.transitions(ticket_id),
        tool_calls=tool_calls,
    )


def _ticket_not_found(ticket_id: UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "ticket_not_found",
            "message": f"Ticket '{ticket_id}' was not found",
        },
    )


def _workflow_not_found(ticket_id: UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "workflow_not_found",
            "message": f"Workflow for ticket '{ticket_id}' was not found",
        },
    )


def _workflow_conflict(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "workflow_conflict",
            "message": message,
        },
    )
