"""HTTP boundary for the five deterministic incident workflows."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from threading import RLock
from typing import Annotated, Protocol, runtime_checkable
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
from backend.models import FaultFamily, IncidentCategory, Ticket, ToolCallRecord
from backend.tools import InMemoryAuditSink
from backend.workflow import (
    DurableWorkflowReportContext,
    UnsupportedWorkflowError,
    WorkflowNotReadyError,
    WorkflowRun,
    WorkflowRunNotFoundError,
    WorkflowTransitionEvent,
)

workflow_router = APIRouter(prefix="/api/workflows", tags=["workflows"])

FILE_SERVER_ID = UUID("10000000-0000-4000-8000-000000000004")
ACCOUNTING_PC_03_ID = UUID("10000000-0000-4000-8000-000000000003")
SQL_SERVER_ID = UUID("10000000-0000-4000-8000-000000000005")
DNS_SERVER_ID = UUID("10000000-0000-4000-8000-000000000006")
INTRANET_WEB_ID = UUID("10000000-0000-4000-8000-000000000007")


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

    def transition_events(self, ticket_id: UUID) -> list[WorkflowTransitionEvent]:
        with self._lock:
            return list(self._events.get(ticket_id, ()))


class InMemoryWorkflowToolAudit(InMemoryAuditSink):
    """Ticket-scoped view over the local append-only tool audit."""

    def tool_calls(self, ticket_id: UUID) -> list[ToolCallRecord]:
        return [record for record in self.records() if record.ticket_id == ticket_id]


@runtime_checkable
class WorkflowService(Protocol):
    async def prepare(self, ticket: Ticket, fault_family: FaultFamily) -> WorkflowRun: ...

    def get(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun: ...

    async def complete(
        self,
        ticket_id: UUID,
        fault_family: FaultFamily | None = None,
    ) -> WorkflowRun: ...


@runtime_checkable
class WorkflowAuditSource(Protocol):
    def transition_events(self, ticket_id: UUID) -> Sequence[WorkflowTransitionEvent]: ...


@runtime_checkable
class WorkflowToolAuditSource(Protocol):
    def tool_calls(self, ticket_id: UUID) -> Sequence[ToolCallRecord]: ...


@runtime_checkable
class WorkflowOperationSource(Protocol):
    def durable_report_context(self, ticket_id: UUID) -> DurableWorkflowReportContext: ...


def get_workflow_service(request: Request) -> WorkflowService:
    workflow = getattr(request.app.state, "workflow_service", None)
    if not isinstance(workflow, WorkflowService):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "workflow_unavailable",
                "message": "The deterministic workflow service is unavailable",
            },
        )
    return workflow


def get_workflow_audit(request: Request) -> WorkflowAuditSource:
    audit = getattr(request.app.state, "workflow_audit", None)
    if not isinstance(audit, WorkflowAuditSource):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "workflow_audit_unavailable",
                "message": "The workflow audit service is unavailable",
            },
        )
    return audit


def get_tool_audit(request: Request) -> WorkflowToolAuditSource:
    audit = getattr(request.app.state, "workflow_tool_audit", None)
    if not isinstance(audit, WorkflowToolAuditSource):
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
@workflow_router.post(
    "/stale-dns/{ticket_id}/prepare",
    response_model=WorkflowRunResponse,
    include_in_schema=False,
)
async def prepare_workflow(
    request: Request,
    ticket_id: UUID,
    payload: WorkflowCommandRequest,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
    workflow: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> WorkflowRunResponse:
    """Run bounded diagnostics and stop at the exact human approval gate."""

    del payload
    ticket = repo.get(ticket_id)
    if ticket is None:
        raise _ticket_not_found(ticket_id)
    try:
        family = _fault_family_for_ticket(ticket)
        if _is_legacy_stale_dns_route(request) and family is not FaultFamily.STALE_DNS_RECORD:
            raise UnsupportedWorkflowError("legacy stale-DNS route only accepts stale-DNS tickets")
        result = await workflow.prepare(ticket, family)
    except (UnsupportedWorkflowError, WorkflowNotReadyError) as exc:
        raise _workflow_conflict(str(exc)) from exc
    return WorkflowRunResponse.model_validate(result.model_dump())


@workflow_router.get(
    "/{ticket_id}",
    response_model=WorkflowRunResponse,
)
@workflow_router.get(
    "/stale-dns/{ticket_id}",
    response_model=WorkflowRunResponse,
    include_in_schema=False,
)
def get_workflow(
    request: Request,
    ticket_id: UUID,
    workflow: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> WorkflowRunResponse:
    """Return the current workflow view without changing state."""

    try:
        family = FaultFamily.STALE_DNS_RECORD if _is_legacy_stale_dns_route(request) else None
        return WorkflowRunResponse.model_validate(workflow.get(ticket_id, family).model_dump())
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc


@workflow_router.post(
    "/{ticket_id}/complete",
    response_model=WorkflowRunResponse,
)
@workflow_router.post(
    "/stale-dns/{ticket_id}/complete",
    response_model=WorkflowRunResponse,
    include_in_schema=False,
)
async def complete_workflow(
    request: Request,
    ticket_id: UUID,
    payload: WorkflowCommandRequest,
    workflow: Annotated[WorkflowService, Depends(get_workflow_service)],
) -> WorkflowRunResponse:
    """Execute only the action already authorized by the exact approval gate."""

    del payload
    try:
        family = FaultFamily.STALE_DNS_RECORD if _is_legacy_stale_dns_route(request) else None
        result = await workflow.complete(ticket_id, family)
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc
    except WorkflowNotReadyError as exc:
        raise _workflow_conflict(str(exc)) from exc
    return WorkflowRunResponse.model_validate(result.model_dump())


@workflow_router.get(
    "/{ticket_id}/audit",
    response_model=WorkflowAuditResponse,
)
@workflow_router.get(
    "/stale-dns/{ticket_id}/audit",
    response_model=WorkflowAuditResponse,
    include_in_schema=False,
)
def get_workflow_audit_view(
    request: Request,
    ticket_id: UUID,
    workflow: Annotated[WorkflowService, Depends(get_workflow_service)],
    workflow_audit: Annotated[WorkflowAuditSource, Depends(get_workflow_audit)],
    tool_audit: Annotated[WorkflowToolAuditSource, Depends(get_tool_audit)],
) -> WorkflowAuditResponse:
    """Return defensive copies of evidence, transitions, and tool-call records."""

    try:
        family = FaultFamily.STALE_DNS_RECORD if _is_legacy_stale_dns_route(request) else None
        run = workflow.get(ticket_id, family)
    except WorkflowRunNotFoundError as exc:
        raise _workflow_not_found(ticket_id) from exc
    return WorkflowAuditResponse(
        ticket_id=ticket_id,
        evidence=run.evidence,
        transitions=transition_views(workflow_audit, ticket_id),
        tool_calls=list(tool_audit.tool_calls(ticket_id)),
    )


def transition_views(
    audit: WorkflowAuditSource,
    ticket_id: UUID,
) -> list[WorkflowTransitionResponse]:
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
        for event in audit.transition_events(ticket_id)
    ]


def _fault_family_for_ticket(ticket: Ticket) -> FaultFamily:
    """Select a closed workflow policy only from trusted ticket fields."""

    if ticket.category is None or ticket.affected_asset_id is None:
        raise UnsupportedWorkflowError(
            "ticket category and affected asset do not match a supported workflow"
        )
    signature = (ticket.category, ticket.affected_asset_id)
    families: dict[tuple[IncidentCategory, UUID], FaultFamily] = {
        (
            IncidentCategory.DNS_FAILURE,
            ACCOUNTING_PC_03_ID,
        ): FaultFamily.STALE_DNS_RECORD,
        (
            IncidentCategory.DATABASE_CONNECTION_FAILURE,
            SQL_SERVER_ID,
        ): FaultFamily.SQL_SERVICE_STOPPED,
        (
            IncidentCategory.DISK_SPACE_EXHAUSTION,
            FILE_SERVER_ID,
        ): FaultFamily.DISK_FULL,
        (
            IncidentCategory.HIGH_RESOURCE_USAGE,
            INTRANET_WEB_ID,
        ): FaultFamily.HIGH_CPU,
        (
            IncidentCategory.DNS_FAILURE,
            DNS_SERVER_ID,
        ): FaultFamily.DNS_SERVER_UNREACHABLE,
    }
    try:
        return families[signature]
    except KeyError as exc:
        raise UnsupportedWorkflowError(
            "ticket category and affected asset do not match a supported workflow"
        ) from exc


def _is_legacy_stale_dns_route(request: Request) -> bool:
    route = request.scope.get("route")
    return getattr(route, "path", "").startswith("/api/workflows/stale-dns/")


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
