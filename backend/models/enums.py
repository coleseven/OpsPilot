"""Controlled vocabularies used across agents, tools, and workflow state."""

from __future__ import annotations

from enum import StrEnum


class AgentRole(StrEnum):
    TRIAGE = "triage"
    INVESTIGATOR = "investigator"
    REMEDIATION_PLANNER = "remediation_planner"
    REMEDIATOR = "remediator"
    VERIFIER = "verifier"


class IncidentCategory(StrEnum):
    DNS_FAILURE = "dns_failure"
    SERVICE_UNAVAILABLE = "service_unavailable"
    DATABASE_CONNECTION_FAILURE = "database_connection_failure"
    DISK_SPACE_EXHAUSTION = "disk_space_exhaustion"
    HIGH_RESOURCE_USAGE = "high_cpu_or_memory_usage"


class FaultFamily(StrEnum):
    """The complete, closed v1 deterministic fault catalog."""

    STALE_DNS_RECORD = "stale_dns_record"
    SQL_SERVICE_STOPPED = "sql_service_stopped"
    DISK_FULL = "disk_full"
    HIGH_CPU = "high_cpu"
    DNS_SERVER_UNREACHABLE = "dns_server_unreachable"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TicketStatus(StrEnum):
    NEW = "new"
    TRIAGED = "triaged"
    INVESTIGATING = "investigating"
    DIAGNOSED = "diagnosed"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REMEDIATING = "remediating"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    FAILED = "failed"


class AssetType(StrEnum):
    WORKSTATION = "workstation"
    SERVER = "server"
    NETWORK_DEVICE = "network_device"


class ServiceState(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    DEGRADED = "degraded"
    UNREACHABLE = "unreachable"
    UNKNOWN = "unknown"


class RiskLevel(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ApprovalLevel(StrEnum):
    NONE = "none"
    OPERATOR = "operator"
    ADMIN = "admin"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONSUMED = "consumed"
    EXPIRED = "expired"


class ToolCallOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INDETERMINATE = "indeterminate"
    DENIED = "denied"
    INVALID = "invalid"
