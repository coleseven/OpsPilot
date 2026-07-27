"""Stable exception types raised by the tool gateway."""

from __future__ import annotations

from typing import Any
from uuid import UUID


class ToolGatewayError(RuntimeError):
    code = "tool_gateway_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


class ToolNotFoundError(ToolGatewayError):
    code = "tool_not_found"


class ToolInputValidationError(ToolGatewayError):
    code = "invalid_tool_input"


class ToolOutputValidationError(ToolGatewayError):
    code = "invalid_tool_output"


class ToolAuthorizationError(ToolGatewayError):
    code = "tool_not_allowed"


class ApprovalRequiredError(ToolAuthorizationError):
    code = "approval_required"


class InvalidApprovalError(ToolAuthorizationError):
    code = "invalid_approval"


class ToolExecutionError(ToolGatewayError):
    code = "tool_execution_failed"


class ToolTimeoutError(ToolExecutionError):
    """A bounded asynchronous tool invocation exceeded its deadline."""

    code = "tool_timeout"


class ToolCancellationError(ToolExecutionError):
    """An invocation was externally cancelled before its outcome was known."""

    code = "tool_cancelled"


class ApprovalNotFoundError(InvalidApprovalError):
    code = "approval_not_found"

    def __init__(self, approval_id: UUID) -> None:
        super().__init__(f"approval {approval_id} was not found")
