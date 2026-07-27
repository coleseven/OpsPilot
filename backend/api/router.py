"""API route definitions for health, tickets, and simulator controls."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.api.deps import (
    get_simulator,
    get_ticket_repo,
    require_privileged_simulator,
)
from backend.api.repository import TicketRepository
from backend.api.schemas import (
    FaultResponse,
    HealthResponse,
    ResetResponse,
    SimulatorStateResponse,
    TicketCreate,
)
from backend.models.domain import Asset, Ticket
from backend.models.enums import AssetType
from simulator import FAULT_SCENARIOS, Simulator

health_router = APIRouter(tags=["health"])
api_router = APIRouter(prefix="/api", tags=["api"])


@health_router.get("/health/live", response_model=HealthResponse)
def get_health_live() -> HealthResponse:
    """Liveness probe endpoint."""
    return HealthResponse(status="live")


@health_router.get("/health/ready", response_model=HealthResponse)
def get_health_ready(
    request: Request,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
) -> HealthResponse:
    """Verify ticket storage and the complete configured durable runtime."""
    try:
        repo.health()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "not_ready",
                "message": "Ticket storage is unavailable",
            },
        ) from exc
    if not bool(getattr(request.app.state, "durable_runtime_ready", False)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "not_ready",
                "message": "Durable workflow runtime is unavailable",
            },
        )
    durable_probe = getattr(request.app.state, "durable_runtime_probe", None)
    if durable_probe is not None:
        try:
            durable_probe.health()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "not_ready",
                    "message": "Durable workflow runtime is unavailable",
                },
            ) from exc
    return HealthResponse(status="ready")


@api_router.post("/tickets", response_model=Ticket, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketCreate,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
) -> Ticket:
    """Create a new incident ticket."""
    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        requester=payload.requester,
        affected_asset_id=payload.affected_asset_id,
        severity=payload.severity,
        category=payload.category,
    )
    return repo.create(ticket)


@api_router.get("/tickets", response_model=list[Ticket])
def list_tickets(
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
) -> list[Ticket]:
    """List all incident tickets."""
    return repo.list_all()


@api_router.get("/tickets/{ticket_id}", response_model=Ticket)
def get_ticket(
    ticket_id: UUID,
    repo: Annotated[TicketRepository, Depends(get_ticket_repo)],
) -> Ticket:
    """Get an incident ticket by ID."""
    ticket = repo.get(ticket_id)
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": f"Ticket '{ticket_id}' was not found",
            },
        )
    return ticket


@api_router.post(
    "/simulator/reset",
    response_model=ResetResponse,
    dependencies=[Depends(require_privileged_simulator)],
)
def reset_simulator(
    simulator: Annotated[Simulator, Depends(get_simulator)],
) -> ResetResponse:
    """Reset simulator to healthy baseline (privileged endpoint)."""
    simulator.reset()
    return ResetResponse(status="reset", active_fault=simulator.active_fault)


@api_router.post(
    "/simulator/faults/{scenario}",
    response_model=FaultResponse,
    dependencies=[Depends(require_privileged_simulator)],
)
def inject_simulator_fault(
    scenario: str,
    simulator: Annotated[Simulator, Depends(get_simulator)],
) -> FaultResponse:
    """Inject a deterministic fault scenario into the simulator (privileged endpoint)."""
    normalized = scenario.strip().lower()
    if normalized not in FAULT_SCENARIOS:
        choices = ", ".join(FAULT_SCENARIOS)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "invalid_fault",
                "message": f"Unknown fault scenario '{scenario}'; choose one of: {choices}",
            },
        )
    simulator.inject_fault(normalized)
    return FaultResponse(status="fault_injected", active_fault=normalized)


@api_router.get("/simulator/assets", response_model=list[Asset])
def list_simulator_assets(
    simulator: Annotated[Simulator, Depends(get_simulator)],
) -> list[Asset]:
    """List all assets registered in the simulator."""
    assets: list[Asset] = []
    for raw_asset in simulator.assets.values():
        asset = Asset(
            id=raw_asset.id,
            hostname=raw_asset.hostname,
            asset_type=AssetType(raw_asset.asset_type),
            ip_address=raw_asset.ip_address,
            operating_system=raw_asset.operating_system,
            owner=raw_asset.owner,
            services=list(raw_asset.services.keys()),
        )
        assets.append(asset)
    return assets


@api_router.get("/simulator/state", response_model=SimulatorStateResponse)
def get_simulator_state(
    simulator: Annotated[Simulator, Depends(get_simulator)],
) -> SimulatorStateResponse:
    """Get current simulator state overview."""
    return SimulatorStateResponse(
        active_fault=simulator.active_fault,
        state_revision=simulator.state_revision,
        asset_count=len(simulator.assets),
        ticket_count=len(simulator.tickets),
        event_count=sum(len(events) for events in simulator.events.values()),
    )
