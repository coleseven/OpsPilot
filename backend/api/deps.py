"""FastAPI dependency providers for runtime state and security policies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from backend.api.repository import TicketRepository
from backend.config import Settings
from simulator import Simulator


def get_settings(request: Request) -> Settings:
    """Retrieve settings from app state."""
    settings: Settings = request.app.state.settings
    return settings


def get_simulator(request: Request) -> Simulator:
    """Retrieve simulator from app state."""
    simulator: Simulator = request.app.state.simulator
    return simulator


def get_ticket_repo(request: Request) -> TicketRepository:
    """Retrieve ticket repository from app state."""
    repo: TicketRepository = request.app.state.ticket_repo
    return repo


def require_privileged_simulator(
    settings: Annotated[Settings, Depends(get_settings)],
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    """Verify that simulator controls are enabled and caller provided a valid admin token."""
    if not settings.enable_simulator_controls or not settings.admin_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "controls_disabled",
                "message": "Simulator privileged controls are disabled",
            },
        )

    if not x_admin_token or not settings.verify_admin_token(x_admin_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "unauthorized",
                "message": "Missing or invalid admin token",
            },
        )
