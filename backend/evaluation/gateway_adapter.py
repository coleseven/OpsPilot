"""Narrow read-only ToolGateway adapter for deterministic evaluation candidates."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from backend.models import AgentRole, ToolCallRecord
from backend.tools import ToolExecutionContext, ToolGateway


class EvaluationToolBudgetExhausted(RuntimeError):
    """Raised before a candidate can exceed its configured diagnostic budget."""


class GatewayDiagnosticBackend:
    """Expose only named diagnostic methods through the normal audited gateway.

    The predictor receives this object instead of a ``Simulator``. It therefore
    cannot inspect ``active_fault``, seeded ticket metadata, or private answer
    keys, and it has no generic method capable of invoking a write tool.
    """

    def __init__(
        self,
        gateway: ToolGateway,
        *,
        ticket_id: UUID,
        max_calls: int,
    ) -> None:
        if isinstance(max_calls, bool) or max_calls < 0:
            raise ValueError("max_calls must be a non-negative integer")
        self._gateway = gateway
        self._context = ToolExecutionContext(
            ticket_id=ticket_id,
            agent_role=AgentRole.INVESTIGATOR,
            actor_id="evaluation-investigator",
        )
        self._max_calls = max_calls
        self._attempts = 0
        self._records: list[ToolCallRecord] = []

    @property
    def records(self) -> tuple[ToolCallRecord, ...]:
        """Return defensive copies of the calls made by this candidate."""

        return tuple(record.model_copy(deep=True) for record in self._records)

    @property
    def attempts(self) -> int:
        """Return all attempted calls, including gateway-rejected calls."""

        return self._attempts

    def get_asset(self, *, asset_id: UUID) -> Mapping[str, Any]:
        return self._execute("get_asset", {"asset_id": str(asset_id)})

    def resolve_hostname(self, *, hostname: str) -> Mapping[str, Any]:
        return self._execute("resolve_hostname", {"hostname": hostname})

    def check_service_status(
        self,
        *,
        asset_id: UUID,
        service_name: str,
    ) -> Mapping[str, Any]:
        return self._execute(
            "check_service_status",
            {"asset_id": str(asset_id), "service_name": service_name},
        )

    def query_system_metrics(self, *, asset_id: UUID) -> Mapping[str, Any]:
        return self._execute("query_system_metrics", {"asset_id": str(asset_id)})

    def check_disk_usage(
        self,
        *,
        asset_id: UUID,
        mount: str = "/",
    ) -> Mapping[str, Any]:
        return self._execute(
            "check_disk_usage",
            {"asset_id": str(asset_id), "mount": mount},
        )

    def check_port(self, *, asset_id: UUID, port: int) -> Mapping[str, Any]:
        return self._execute(
            "check_port",
            {"asset_id": str(asset_id), "port": port},
        )

    def get_recent_events(
        self,
        *,
        asset_id: UUID,
        limit: int = 20,
    ) -> Mapping[str, Any]:
        return self._execute(
            "get_recent_events",
            {"asset_id": str(asset_id), "limit": limit},
        )

    def search_runbooks(self, *, query: str, limit: int = 5) -> Mapping[str, Any]:
        return self._execute("search_runbooks", {"query": query, "limit": limit})

    def _execute(self, tool_name: str, payload: dict[str, Any]) -> Mapping[str, Any]:
        if self._attempts >= self._max_calls:
            raise EvaluationToolBudgetExhausted(
                f"evaluation diagnostic budget of {self._max_calls} calls was exhausted"
            )
        self._attempts += 1
        spec = self._gateway.registry.get(tool_name)
        if spec.state_changing:
            raise RuntimeError("evaluation candidate attempted to cross the read-only boundary")
        result, record = asyncio.run(
            self._gateway.execute_with_record(tool_name, payload, self._context)
        )
        self._records.append(record)
        return result.model_dump(mode="python")
