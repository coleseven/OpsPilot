"""Validated, permissioned, approval-gated, and audited tool execution."""

from __future__ import annotations

import asyncio
import inspect
import math
import time
from contextlib import suppress
from datetime import datetime
from typing import Any, Protocol, cast
from uuid import UUID

from pydantic import BaseModel, ValidationError

from backend.models import (
    AgentRole,
    ApprovalLevel,
    ApprovalRecord,
    ContractModel,
    JsonObject,
    RiskLevel,
    ToolCallOutcome,
    ToolCallRecord,
)

from .approval import ApprovalGate
from .audit import AuditSink, InMemoryAuditSink
from .catalog import build_default_registry
from .exceptions import (
    ApprovalRequiredError,
    ToolAuthorizationError,
    ToolCancellationError,
    ToolExecutionError,
    ToolGatewayError,
    ToolInputValidationError,
    ToolOutputValidationError,
    ToolTimeoutError,
)
from .registry import ToolRegistry, ToolSpec


class ToolBackend(Protocol):
    """Structural interface expected by the gateway.

    Methods are looked up from each ToolSpec's ``simulator_method`` and receive
    validated request fields as keyword arguments. Implementations may be sync
    or async and may return the registered output model or a compatible mapping.

    Production backends should expose a non-negative integer ``state_revision``.
    Backends without one use explicit revisionless compatibility mode: approvals
    remain valid only while the backend continues to report no revision.

    The gateway deadline bounds awaited asynchronous work. Synchronous methods
    and blocking work performed before returning an awaitable must provide their
    own bounded adapter; the deterministic simulator's synchronous methods are
    intentionally in-process and non-blocking.
    """


class ToolExecutionContext(ContractModel):
    ticket_id: UUID
    agent_role: AgentRole
    actor_id: str
    approval_id: UUID | None = None


class ToolGateway:
    def __init__(
        self,
        backend: ToolBackend,
        *,
        registry: ToolRegistry | None = None,
        approvals: ApprovalGate | None = None,
        audit_sink: AuditSink | None = None,
        async_timeout_seconds: float = 5.0,
    ) -> None:
        if (
            isinstance(async_timeout_seconds, bool)
            or not isinstance(async_timeout_seconds, int | float)
            or not math.isfinite(async_timeout_seconds)
            or async_timeout_seconds <= 0
        ):
            raise ValueError("async_timeout_seconds must be a finite positive number")
        self.backend = backend
        self.registry = registry or build_default_registry()
        self.approvals = approvals or ApprovalGate()
        self.audit_sink = audit_sink or InMemoryAuditSink()
        self.async_timeout_seconds = float(async_timeout_seconds)

    def request_approval(
        self,
        tool_name: str,
        payload: BaseModel | dict[str, Any],
        *,
        ticket_id: UUID,
        requested_by: str,
        reason: str,
    ) -> ApprovalRecord:
        spec = self.registry.get(tool_name)
        request = self._validate_input(spec, payload)
        return self.approvals.request(
            ticket_id=ticket_id,
            spec=spec,
            payload=request,
            state_revision=self._backend_state_revision(),
            requested_by=requested_by,
            reason=reason,
        )

    async def execute(
        self,
        tool_name: str,
        payload: BaseModel | dict[str, Any],
        context: ToolExecutionContext,
    ) -> BaseModel:
        result, _ = await self.execute_with_record(tool_name, payload, context)
        return result

    async def execute_with_record(
        self,
        tool_name: str,
        payload: BaseModel | dict[str, Any],
        context: ToolExecutionContext,
    ) -> tuple[BaseModel, ToolCallRecord]:
        started = time.perf_counter()
        spec: ToolSpec | None = None
        request: BaseModel | None = None
        request_payload = _safe_json_object(payload)
        approval: ApprovalRecord | None = None

        try:
            spec = self.registry.get(tool_name)
            request = self._validate_input(spec, payload)
            request_payload = _safe_json_object(request)
            self._authorize_role(spec, context.agent_role)
            approval = self._authorize_approval(spec, request, context)
            raw_result = await self._invoke(spec, request)
            try:
                result = spec.output_model.model_validate(raw_result)
            except ValidationError as exc:
                raise ToolOutputValidationError(
                    f"{tool_name} returned output that violates its contract",
                    details={
                        "validation_errors": exc.errors(
                            include_url=False,
                            include_input=False,
                        )
                    },
                ) from exc
        except asyncio.CancelledError:
            cancelled = ToolCancellationError(
                f"{tool_name} execution was cancelled",
                details={
                    "retryable": False,
                    "state_reconciliation_required": bool(
                        spec is not None and spec.state_changing and approval is not None
                    ),
                },
            )
            self._record_failure(
                context=context,
                tool_name=tool_name,
                spec=spec,
                request_payload=request_payload,
                started=started,
                approval=approval,
                error=cancelled,
            )
            raise
        except ToolGatewayError as exc:
            record = self._record_failure(
                context=context,
                tool_name=tool_name,
                spec=spec,
                request_payload=request_payload,
                started=started,
                approval=approval,
                error=exc,
            )
            raise
        except Exception as exc:
            wrapped = ToolExecutionError(
                f"{tool_name} execution failed",
                details={"exception_type": type(exc).__name__},
            )
            self._record_failure(
                context=context,
                tool_name=tool_name,
                spec=spec,
                request_payload=request_payload,
                started=started,
                approval=approval,
                error=wrapped,
            )
            raise wrapped from exc

        record = ToolCallRecord(
            ticket_id=context.ticket_id,
            agent_role=context.agent_role,
            actor_id=context.actor_id,
            tool_name=tool_name,
            request_payload=request_payload,
            response_payload=_safe_json_object(result),
            duration_ms=_duration_ms(started),
            state_changing=spec.state_changing,
            risk_level=spec.risk_level,
            required_approval=spec.required_approval,
            approval_id=approval.id if approval else None,
            approved_by=approval.approved_by if approval else None,
            outcome=ToolCallOutcome.SUCCEEDED,
        )
        self.audit_sink.append(record)
        return result, record

    @staticmethod
    def _validate_input(spec: ToolSpec, payload: BaseModel | dict[str, Any]) -> BaseModel:
        try:
            return spec.input_model.model_validate(payload)
        except ValidationError as exc:
            raise ToolInputValidationError(
                f"input for {spec.name} violates its contract",
                details={"validation_errors": exc.errors(include_url=False, include_input=False)},
            ) from exc

    @staticmethod
    def _authorize_role(spec: ToolSpec, role: AgentRole) -> None:
        if role not in spec.allowed_roles:
            raise ToolAuthorizationError(
                f"role {role.value!r} is not allowed to call {spec.name!r}",
                details={"allowed_roles": sorted(item.value for item in spec.allowed_roles)},
            )

    def _authorize_approval(
        self,
        spec: ToolSpec,
        request: BaseModel,
        context: ToolExecutionContext,
    ) -> ApprovalRecord | None:
        if not spec.state_changing:
            if context.approval_id is not None:
                raise ToolAuthorizationError("approval IDs are not accepted for read-only tools")
            return None
        if context.approval_id is None:
            raise ApprovalRequiredError(
                f"{spec.name!r} requires {spec.required_approval.value} approval"
            )
        return self.approvals.consume(
            context.approval_id,
            ticket_id=context.ticket_id,
            spec=spec,
            payload=request,
            current_state_revision=self._backend_state_revision(),
        )

    def _backend_state_revision(self) -> int | None:
        """Return the approval-binding revision or explicit compatibility sentinel."""

        revision = getattr(self.backend, "state_revision", None)
        if revision is None:
            return None
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ToolExecutionError(
                "backend state_revision must be a non-negative integer",
                details={"state_revision": repr(revision)},
            )
        return cast(int, revision)

    async def _invoke(self, spec: ToolSpec, request: BaseModel) -> Any:
        try:
            method = getattr(self.backend, spec.simulator_method)
        except AttributeError as exc:
            raise ToolExecutionError(
                f"backend does not implement {spec.simulator_method!r}"
            ) from exc
        value = method(**request.model_dump(mode="python"))
        if inspect.isawaitable(value):
            task = asyncio.ensure_future(value)
            try:
                done, _ = await asyncio.wait(
                    {task},
                    timeout=self.async_timeout_seconds,
                )
            except asyncio.CancelledError:
                task.cancel()
                task.add_done_callback(_consume_detached_task)
                raise
            if not done:
                task.cancel()
                task.add_done_callback(_consume_detached_task)
                raise ToolTimeoutError(
                    f"{spec.name} exceeded its execution timeout",
                    details={
                        "retryable": not spec.state_changing,
                        "timeout_seconds": self.async_timeout_seconds,
                        "state_reconciliation_required": spec.state_changing,
                    },
                )
            return await task
        return value

    def _record_failure(
        self,
        *,
        context: ToolExecutionContext,
        tool_name: str,
        spec: ToolSpec | None,
        request_payload: JsonObject,
        started: float,
        approval: ApprovalRecord | None,
        error: ToolGatewayError,
    ) -> ToolCallRecord:
        outcome = (
            ToolCallOutcome.INDETERMINATE
            if spec is not None and spec.state_changing and approval is not None
            else ToolCallOutcome.INVALID
            if isinstance(error, (ToolInputValidationError, ToolOutputValidationError))
            else ToolCallOutcome.DENIED
            if isinstance(error, ToolAuthorizationError)
            else ToolCallOutcome.FAILED
        )
        record = ToolCallRecord(
            ticket_id=context.ticket_id,
            agent_role=context.agent_role,
            actor_id=context.actor_id,
            tool_name=tool_name,
            request_payload=request_payload,
            response_payload={
                "error": error.code,
                "details": _safe_json(error.details),
                "state_reconciliation_required": outcome is ToolCallOutcome.INDETERMINATE,
            },
            duration_ms=_duration_ms(started),
            state_changing=spec.state_changing if spec else False,
            risk_level=spec.risk_level if spec else RiskLevel.NONE,
            required_approval=(spec.required_approval if spec else ApprovalLevel.NONE),
            approval_id=approval.id if approval else context.approval_id,
            approved_by=approval.approved_by if approval else None,
            outcome=outcome,
            error_code=error.code,
            error_message=str(error),
        )
        self.audit_sink.append(record)
        return record


def _duration_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def _safe_json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _safe_json(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if _is_sensitive_key(str(key)) else _safe_json(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_safe_json(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (UUID, datetime)):
        return str(value)
    return repr(value)


def _safe_json_object(payload: BaseModel | dict[str, Any]) -> JsonObject:
    value = _safe_json(payload)
    return value if isinstance(value, dict) else {"value": value}


def _is_sensitive_key(key: str) -> bool:
    compact = "".join(character for character in key.lower() if character.isalnum())
    return (
        compact in {"accesskey", "apikey", "authorization", "password", "secret", "token"}
        or compact.startswith("authorization")
        or compact.endswith(("password", "secret", "token"))
    )


def _consume_detached_task(task: asyncio.Future[Any]) -> None:
    """Retrieve a detached task outcome after cancellation without blocking."""

    with suppress(asyncio.CancelledError, Exception):
        task.exception()
