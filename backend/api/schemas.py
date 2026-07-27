"""Pydantic request and response contracts for the API layer."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from backend.models.base import ContractModel, JsonObject
from backend.models.enums import IncidentCategory, Severity

NonEmptyString = Annotated[str, Field(min_length=1)]


class TicketCreate(ContractModel):
    """Strict payload contract for creating a ticket."""

    title: NonEmptyString
    description: NonEmptyString
    requester: NonEmptyString
    affected_asset_id: UUID | None = None
    severity: Severity | None = None
    category: IncidentCategory | None = None


class ErrorDetail(ContractModel):
    """Structured error payload details."""

    code: str
    message: str
    details: JsonObject | list[Any] | None = None


class ErrorResponse(ContractModel):
    """Outer error response container."""

    code: str
    message: str
    details: JsonObject | list[Any] | None = None


class HealthResponse(ContractModel):
    """Minimal health response with no dependency or configuration details."""

    status: Literal["live", "ready"]


class SimulatorStateResponse(ContractModel):
    """Summary of simulator internal state."""

    active_fault: str | None
    state_revision: int = Field(ge=0)
    asset_count: int
    ticket_count: int
    event_count: int


class ResetResponse(ContractModel):
    """Response returned upon simulator reset."""

    status: str = "reset"
    active_fault: str | None = None


class FaultResponse(ContractModel):
    """Response returned upon fault injection."""

    status: str = "fault_injected"
    active_fault: str
