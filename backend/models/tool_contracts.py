"""Typed request and response contracts for the Phase 1 tool catalog."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, IPvAnyAddress, model_validator

from .base import ContractModel, JsonObject
from .domain import Asset, Ticket
from .enums import ServiceState

NonEmptyString = Annotated[str, Field(min_length=1)]
Percentage = Annotated[float, Field(ge=0.0, le=100.0)]


class ToolError(ContractModel):
    code: NonEmptyString
    message: NonEmptyString
    retryable: bool = False
    details: JsonObject = Field(default_factory=dict)


class GetAssetRequest(ContractModel):
    asset_id: UUID


class GetAssetResult(ContractModel):
    found: bool
    asset: Asset | None = None

    @model_validator(mode="after")
    def asset_matches_found(self) -> GetAssetResult:
        if self.found != (self.asset is not None):
            raise ValueError("found must match whether asset is present")
        return self


class GetTicketRequest(ContractModel):
    ticket_id: UUID


class GetTicketResult(ContractModel):
    found: bool
    ticket: Ticket | None = None

    @model_validator(mode="after")
    def ticket_matches_found(self) -> GetTicketResult:
        if self.found != (self.ticket is not None):
            raise ValueError("found must match whether ticket is present")
        return self


class ResolveHostnameRequest(ContractModel):
    hostname: NonEmptyString


class ResolveHostnameResult(ContractModel):
    hostname: NonEmptyString
    resolved: bool
    ip_address: IPvAnyAddress | None = None
    resolver: str | None = None
    error: ToolError | None = None


class CheckServiceStatusRequest(ContractModel):
    asset_id: UUID
    service_name: NonEmptyString


class CheckServiceStatusResult(ContractModel):
    asset_id: UUID
    service_name: NonEmptyString
    exists: bool
    state: ServiceState
    checked_at: datetime
    error: ToolError | None = None


class QuerySystemMetricsRequest(ContractModel):
    asset_id: UUID


class QuerySystemMetricsResult(ContractModel):
    asset_id: UUID
    cpu_percent: Percentage
    memory_percent: Percentage
    collected_at: datetime
    top_processes: list[str] = Field(default_factory=list)
    error: ToolError | None = None


class CheckDiskUsageRequest(ContractModel):
    asset_id: UUID
    mount: str = "/"


class CheckDiskUsageResult(ContractModel):
    asset_id: UUID
    mount: NonEmptyString
    total_bytes: int = Field(gt=0)
    used_bytes: int = Field(ge=0)
    free_bytes: int = Field(ge=0)
    utilization_percent: Percentage
    checked_at: datetime
    error: ToolError | None = None

    @model_validator(mode="after")
    def byte_counts_are_consistent(self) -> CheckDiskUsageResult:
        if self.used_bytes + self.free_bytes > self.total_bytes:
            raise ValueError("used_bytes + free_bytes cannot exceed total_bytes")
        return self


class CheckPortRequest(ContractModel):
    asset_id: UUID
    port: int = Field(ge=1, le=65535)


class CheckPortResult(ContractModel):
    asset_id: UUID
    port: int = Field(ge=1, le=65535)
    reachable: bool
    latency_ms: float | None = Field(default=None, ge=0)
    checked_at: datetime
    error: ToolError | None = None


class SearchRunbooksRequest(ContractModel):
    query: NonEmptyString
    limit: int = Field(default=5, ge=1, le=20)


class RunbookMatch(ContractModel):
    runbook_id: NonEmptyString
    title: NonEmptyString
    excerpt: NonEmptyString
    score: float = Field(ge=0.0, le=1.0)
    citation: NonEmptyString
    content_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    untrusted_content: Literal[True] = True


class SearchRunbooksResult(ContractModel):
    matches: list[RunbookMatch] = Field(default_factory=list)
    error: ToolError | None = None


class GetRecentEventsRequest(ContractModel):
    asset_id: UUID
    limit: int = Field(default=20, ge=1, le=100)


class SystemEvent(ContractModel):
    id: UUID
    asset_id: UUID
    event_type: NonEmptyString
    message: NonEmptyString
    occurred_at: datetime
    metadata: JsonObject = Field(default_factory=dict)


class GetRecentEventsResult(ContractModel):
    events: list[SystemEvent] = Field(default_factory=list)
    error: ToolError | None = None


class RestartServiceRequest(ContractModel):
    asset_id: UUID
    service_name: NonEmptyString


class RestartServiceResult(ContractModel):
    success: bool
    previous_state: ServiceState
    new_state: ServiceState
    error: ToolError | None = None


class UpdateDnsRecordRequest(ContractModel):
    hostname: NonEmptyString
    new_ip: IPvAnyAddress


class UpdateDnsRecordResult(ContractModel):
    success: bool
    hostname: NonEmptyString
    previous_ip: IPvAnyAddress | None = None
    new_ip: IPvAnyAddress
    error: ToolError | None = None


class DeleteTempFilesRequest(ContractModel):
    asset_id: UUID
    max_bytes: int | None = Field(default=None, gt=0)


class DeleteTempFilesResult(ContractModel):
    success: bool
    deleted_files: int = Field(ge=0)
    reclaimed_bytes: int = Field(ge=0)
    error: ToolError | None = None


class RestartProcessRequest(ContractModel):
    asset_id: UUID
    process_name: NonEmptyString


class RestartProcessResult(ContractModel):
    success: bool
    process_name: NonEmptyString
    previous_pid: int | None = Field(default=None, gt=0)
    new_pid: int | None = Field(default=None, gt=0)
    error: ToolError | None = None


class ClearSimulatedCacheRequest(ContractModel):
    asset_id: UUID


class ClearSimulatedCacheResult(ContractModel):
    success: bool
    cleared_entries: int = Field(ge=0)
    reclaimed_bytes: int = Field(ge=0)
    error: ToolError | None = None
