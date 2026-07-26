"""Public persistence API."""

from .approvals import SQLAlchemyApprovalStore
from .audit import SQLAlchemyToolCallAuditSink
from .base import Base
from .models import (
    ApprovalRecord,
    AssetRecord,
    AuditEventRecord,
    TicketRecord,
    ToolCallRecord,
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

__all__ = [
    "ApprovalRecord",
    "AssetRecord",
    "AuditEventRecord",
    "Base",
    "DuplicateAssetError",
    "DuplicateTicketError",
    "SQLAlchemyApprovalStore",
    "SQLAlchemyAssetRepository",
    "SQLAlchemyAuditRepository",
    "SQLAlchemyTicketRepository",
    "SQLAlchemyTicketService",
    "SQLAlchemyToolCallAuditSink",
    "SQLAlchemyWorkflowStateRepository",
    "SessionFactory",
    "TicketRecord",
    "ToolCallRecord",
    "WorkflowStateConflictError",
    "WorkflowStateNotFoundError",
    "WorkflowStateRecord",
    "create_all",
    "create_engine_and_session_factory",
    "session_scope",
]
