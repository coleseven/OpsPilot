"""Public persistence API."""

from .approvals import SQLAlchemyApprovalStore
from .audit import SQLAlchemyToolCallAuditSink
from .base import Base
from .models import (
    ApprovalRecord,
    AssetRecord,
    AuditEventRecord,
    RemediationOperationRecord,
    TicketRecord,
    ToolCallRecord,
    WorkflowRunRecord,
    WorkflowStateRecord,
)
from .repositories import (
    DuplicateAssetError,
    DuplicateTicketError,
    SQLAlchemyAssetRepository,
    SQLAlchemyAuditRepository,
    SQLAlchemyTicketRepository,
    SQLAlchemyTicketService,
)
from .session import (
    SessionFactory,
    create_all,
    create_engine_and_session_factory,
    session_scope,
)
from .workflow import (
    SQLAlchemyWorkflowStateRepository,
    WorkflowStateConflictError,
    WorkflowStateNotFoundError,
)
from .workflow_runs import (
    RemediationOperationConflictError,
    SQLAlchemyWorkflowRunRepository,
    WorkflowRunClaimError,
    WorkflowRunConflictError,
    WorkflowRunNotFoundError,
)

__all__ = [
    "ApprovalRecord",
    "AssetRecord",
    "AuditEventRecord",
    "Base",
    "DuplicateAssetError",
    "DuplicateTicketError",
    "RemediationOperationConflictError",
    "RemediationOperationRecord",
    "SQLAlchemyApprovalStore",
    "SQLAlchemyAssetRepository",
    "SQLAlchemyAuditRepository",
    "SQLAlchemyTicketRepository",
    "SQLAlchemyTicketService",
    "SQLAlchemyToolCallAuditSink",
    "SQLAlchemyWorkflowRunRepository",
    "SQLAlchemyWorkflowStateRepository",
    "SessionFactory",
    "TicketRecord",
    "ToolCallRecord",
    "WorkflowRunClaimError",
    "WorkflowRunConflictError",
    "WorkflowRunNotFoundError",
    "WorkflowRunRecord",
    "WorkflowStateConflictError",
    "WorkflowStateNotFoundError",
    "WorkflowStateRecord",
    "create_all",
    "create_engine_and_session_factory",
    "session_scope",
]
