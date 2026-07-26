"""Permissioned tool gateway public API."""

from .approval import ApprovalGate, ApprovalStore, InMemoryApprovalStore, payload_digest
from .audit import AuditSink, InMemoryAuditSink
from .catalog import build_default_registry
from .exceptions import (
    ApprovalNotFoundError,
    ApprovalRequiredError,
    InvalidApprovalError,
    ToolAuthorizationError,
    ToolExecutionError,
    ToolGatewayError,
    ToolInputValidationError,
    ToolNotFoundError,
    ToolOutputValidationError,
)
from .gateway import ToolBackend, ToolExecutionContext, ToolGateway
from .registry import ToolRegistry, ToolSpec

__all__ = [
    "ApprovalGate",
    "ApprovalNotFoundError",
    "ApprovalRequiredError",
    "ApprovalStore",
    "AuditSink",
    "InMemoryApprovalStore",
    "InMemoryAuditSink",
    "InvalidApprovalError",
    "ToolAuthorizationError",
    "ToolBackend",
    "ToolExecutionContext",
    "ToolExecutionError",
    "ToolGateway",
    "ToolGatewayError",
    "ToolInputValidationError",
    "ToolNotFoundError",
    "ToolOutputValidationError",
    "ToolRegistry",
    "ToolSpec",
    "build_default_registry",
    "payload_digest",
]
