"""FastAPI application factory for OpsPilot."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import SQLAlchemyError

from backend.api import InMemoryTicketRepository, TicketRepository, api_router, health_router
from backend.api.advisory_router import advisory_router
from backend.api.approval_router import approval_router
from backend.api.approval_schemas import ApproverIdentity
from backend.api.report_router import report_router
from backend.api.workflow_router import (
    InMemoryWorkflowAudit,
    InMemoryWorkflowToolAudit,
    workflow_router,
)
from backend.config import Settings
from backend.database import (
    DuplicateTicketError,
    SimulatorStateConflictError,
    SQLAlchemyDurableWorkflowService,
    SQLAlchemySimulatorService,
    SQLAlchemyTicketService,
    create_engine_and_session_factory,
)
from backend.models.domain import Ticket
from backend.observability import (
    REQUEST_ID_HEADER,
    configure_request_logger,
    log_request,
    resolve_request_id,
    route_template,
)
from backend.providers import (
    OllamaProviderConfig,
    OllamaStructuredProvider,
    StructuredGenerationBoundary,
    WorkflowAdvisoryService,
)
from backend.tools import ApprovalGate, ToolGateway
from backend.workflow import DeterministicWorkflowService
from simulator import Simulator


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Dispose an application-owned database engine during shutdown."""

    yield
    engine = getattr(app.state, "database_engine", None)
    if engine is not None:
        engine.dispose()


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Standardize HTTP exception format."""
    del request
    if not isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        detail_dict: dict[str, Any] = exc.detail
        code = str(detail_dict.get("code", "http_error"))
        message = str(detail_dict.get("message", "An error occurred"))
        details = detail_dict.get("details")
    else:
        code_map = {
            404: "not_found",
            401: "unauthorized",
            403: "forbidden",
            400: "bad_request",
            409: "conflict",
            422: "validation_error",
        }
        code = code_map.get(exc.status_code, "http_error")
        message = str(exc.detail) if exc.detail else "An error occurred"
        details = None

    return JSONResponse(
        status_code=exc.status_code,
        content={"code": code, "message": message, "details": details},
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Standardize Pydantic/FastAPI validation error format."""
    del request
    if not isinstance(exc, RequestValidationError):
        raise exc
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "code": "validation_error",
            "message": "Request validation failed",
            "details": exc.errors(),
        },
    )


async def duplicate_ticket_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Translate repository uniqueness failures without exposing database details."""

    del request
    if not isinstance(exc, DuplicateTicketError):
        raise exc
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "code": "ticket_conflict",
            "message": "A ticket with that identifier already exists",
            "details": None,
        },
    )


def create_app(
    settings: Settings | None = None,
    simulator: Simulator | None = None,
    ticket_repo: TicketRepository | None = None,
    approval_gate: ApprovalGate | None = None,
    approver_tokens: Mapping[str, ApproverIdentity | tuple[str, object] | Mapping[str, object]]
    | None = None,
    request_logger: logging.Logger | None = None,
    workflow_advisory_service: WorkflowAdvisoryService | None = None,
) -> FastAPI:
    """Factory function creating a configured FastAPI application.

    Inject runtime dependencies explicitly to support deterministic testing.
    Do not mutate global state on import.
    """
    resolved_settings = settings or Settings.from_env()
    resolved_simulator = simulator or Simulator()
    database_engine = None
    durable_simulator = None
    durable_workflow = None
    database_url = resolved_settings.database_connection_url()

    if ticket_repo is None:
        if database_url:
            database_engine, session_factory = create_engine_and_session_factory(database_url)
            resolved_repo: TicketRepository = SQLAlchemyTicketService(session_factory)
            durable_simulator = SQLAlchemySimulatorService(session_factory)
            try:
                durable_simulator.ensure_initialized(resolved_simulator)
            except (SQLAlchemyError, SimulatorStateConflictError):
                # Migration/readiness failures remain observable through health
                # while workflow execution stays unavailable.
                durable_simulator = None
            else:
                durable_workflow = SQLAlchemyDurableWorkflowService(session_factory)
        else:
            initial_tickets: list[Ticket] = []
            for raw_ticket in resolved_simulator.tickets.values():
                initial_tickets.append(Ticket(**raw_ticket))
            resolved_repo = InMemoryTicketRepository(initial_tickets)
    else:
        resolved_repo = ticket_repo

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.version,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.request_logger = request_logger or configure_request_logger(
        resolved_settings.log_level
    )
    app.state.simulator = durable_simulator or resolved_simulator
    app.state.ticket_repo = resolved_repo
    app.state.database_engine = database_engine
    app.state.durable_runtime_ready = database_engine is None or (
        durable_simulator is not None and durable_workflow is not None
    )
    app.state.durable_runtime_probe = durable_simulator
    resolved_approval_gate = approval_gate
    if database_engine is None and resolved_approval_gate is None:
        resolved_approval_gate = ApprovalGate()
    app.state.approval_gate = resolved_approval_gate
    app.state.approval_session_factory = (
        session_factory if database_engine is not None and resolved_approval_gate is None else None
    )
    app.state.workflow_service = None
    app.state.stale_dns_workflow = None
    app.state.workflow_audit = None
    app.state.workflow_tool_audit = None
    if durable_workflow is not None:
        app.state.workflow_service = durable_workflow
        app.state.stale_dns_workflow = durable_workflow
        app.state.workflow_audit = durable_workflow
        app.state.workflow_tool_audit = durable_workflow
    elif resolved_approval_gate is not None:
        workflow_audit = InMemoryWorkflowAudit()
        tool_audit = InMemoryWorkflowToolAudit()
        gateway = ToolGateway(
            resolved_simulator,
            approvals=resolved_approval_gate,
            audit_sink=tool_audit,
        )
        workflow_service = DeterministicWorkflowService(
            gateway,
            clock=lambda: datetime.now(UTC),
            transition_observer=workflow_audit.append,
        )
        app.state.workflow_service = workflow_service
        # Compatibility for existing local integrations; both names point to
        # the same run store, so a ticket cannot start two family workflows.
        app.state.stale_dns_workflow = workflow_service
        app.state.workflow_audit = workflow_audit
        app.state.workflow_tool_audit = tool_audit
    resolved_approver_tokens = dict(approver_tokens or {})
    if (
        approver_tokens is None
        and resolved_settings.approver_token is not None
        and resolved_settings.approver_actor_id is not None
        and resolved_settings.approver_level is not None
    ):
        resolved_approver_tokens[resolved_settings.approver_token.get_secret_value()] = (
            ApproverIdentity(
                actor_id=resolved_settings.approver_actor_id,
                approval_level=resolved_settings.approver_level,
            )
        )
    app.state.approver_tokens = resolved_approver_tokens
    if workflow_advisory_service is not None:
        app.state.workflow_advisory_service = workflow_advisory_service
    elif resolved_settings.model_provider == "ollama":
        if resolved_settings.ollama_model is None:
            raise ValueError("Ollama model is required when the provider is enabled")
        local_provider = OllamaStructuredProvider(
            OllamaProviderConfig(
                model=resolved_settings.ollama_model,
                endpoint=resolved_settings.ollama_endpoint,
            )
        )
        app.state.workflow_advisory_service = WorkflowAdvisoryService(
            StructuredGenerationBoundary(local_provider)
        )
    else:
        app.state.workflow_advisory_service = None

    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(DuplicateTicketError, duplicate_ticket_exception_handler)

    @app.middleware("http")
    async def request_observability(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        started = perf_counter()
        response_status = status.HTTP_500_INTERNAL_SERVER_ERROR
        try:
            response: Response = await call_next(request)
            response_status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            log_request(
                request.app.state.request_logger,
                request_id=request_id,
                method=request.method,
                route=route_template(request.scope),
                status_code=response_status,
                duration_ms=max(0, round((perf_counter() - started) * 1000)),
            )

    app.include_router(health_router)
    app.include_router(api_router)
    app.include_router(approval_router)
    app.include_router(workflow_router)
    app.include_router(report_router)
    app.include_router(advisory_router)

    return app
