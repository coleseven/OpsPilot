"""Add durable workflow aggregate and remediation operation claims."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_durable_workflow_runs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column(
            "ticket_id",
            sa.Uuid(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("context_schema_version", sa.Integer(), nullable=False),
        sa.Column("fault_family", sa.String(40), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("workflow_revision", sa.Integer(), nullable=False),
        sa.Column("storage_revision", sa.Integer(), nullable=False),
        sa.Column("runtime_epoch", sa.Uuid(), nullable=False),
        sa.Column("view", json_type, nullable=False),
        sa.Column("remediation_tool_name", sa.String(100), nullable=True),
        sa.Column("remediation_payload", json_type, nullable=True),
        sa.Column(
            "approval_id",
            sa.Uuid(),
            sa.ForeignKey("approvals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approval_payload_digest", sa.String(64), nullable=True),
        sa.Column("approval_risk_level", sa.String(20), nullable=True),
        sa.Column("approval_required_level", sa.String(20), nullable=True),
        sa.Column("approval_state_revision", sa.Integer(), nullable=True),
        sa.Column("strategy_state", json_type, nullable=False),
        sa.Column("write_state", sa.String(20), nullable=False),
        sa.Column("write_claim_token", sa.Uuid(), nullable=True, unique=True),
        sa.Column("write_claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("write_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remediation_state_revision", sa.Integer(), nullable=True),
        sa.Column(
            "remediation_tool_call_id",
            sa.Uuid(),
            sa.ForeignKey("tool_calls.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "context_schema_version = 1",
            name="ck_workflow_runs_context_schema_version",
        ),
        sa.CheckConstraint(
            "workflow_revision >= 0",
            name="ck_workflow_runs_workflow_revision",
        ),
        sa.CheckConstraint(
            "storage_revision >= 0",
            name="ck_workflow_runs_storage_revision",
        ),
        sa.CheckConstraint(
            "fault_family IN "
            "('stale_dns_record', 'sql_service_stopped', 'disk_full', 'high_cpu', "
            "'dns_server_unreachable')",
            name="ck_workflow_runs_fault_family",
        ),
        sa.CheckConstraint(
            "status IN "
            "('new', 'triaged', 'investigating', 'diagnosed', 'awaiting_approval', "
            "'approved', 'remediating', 'verifying', 'resolved', 'escalated', 'failed')",
            name="ck_workflow_runs_status",
        ),
        sa.CheckConstraint(
            "write_state IN ('not_claimed', 'claimed', 'succeeded', 'failed', 'indeterminate')",
            name="ck_workflow_runs_write_state",
        ),
        sa.UniqueConstraint("approval_id", name="uq_workflow_runs_approval_id"),
    )
    op.create_index("ix_workflow_runs_fault_family", "workflow_runs", ["fault_family"])
    op.create_index("ix_workflow_runs_status", "workflow_runs", ["status"])
    op.create_index("ix_workflow_runs_runtime_epoch", "workflow_runs", ["runtime_epoch"])
    op.create_index("ix_workflow_runs_write_state", "workflow_runs", ["write_state"])

    op.create_table(
        "remediation_operations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Uuid(),
            sa.ForeignKey("workflow_runs.ticket_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "approval_id",
            sa.Uuid(),
            sa.ForeignKey("approvals.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("request_payload", json_type, nullable=False),
        sa.Column("payload_digest", sa.String(64), nullable=False),
        sa.Column("runtime_epoch", sa.Uuid(), nullable=False),
        sa.Column("state_revision_before", sa.Integer(), nullable=False),
        sa.Column("state_revision_after", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("reconciliation_required", sa.Boolean(), nullable=False),
        sa.Column(
            "tool_call_id",
            sa.Uuid(),
            sa.ForeignKey("tool_calls.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state_revision_before >= 0",
            name="ck_remediation_operations_revision_before",
        ),
        sa.CheckConstraint(
            "state_revision_after IS NULL OR state_revision_after >= 0",
            name="ck_remediation_operations_revision_after",
        ),
        sa.CheckConstraint(
            "outcome IN ('claimed', 'succeeded', 'failed', 'indeterminate')",
            name="ck_remediation_operations_outcome",
        ),
        sa.CheckConstraint(
            "(outcome = 'claimed' AND completed_at IS NULL "
            "AND state_revision_after IS NULL AND tool_call_id IS NULL) "
            "OR (outcome <> 'claimed' AND completed_at IS NOT NULL)",
            name="ck_remediation_operations_completion",
        ),
        sa.CheckConstraint(
            "outcome <> 'succeeded' "
            "OR (state_revision_after IS NOT NULL AND tool_call_id IS NOT NULL)",
            name="ck_remediation_operations_success",
        ),
        sa.CheckConstraint(
            "(outcome = 'indeterminate' AND reconciliation_required) "
            "OR (outcome <> 'indeterminate' AND NOT reconciliation_required)",
            name="ck_remediation_operations_reconciliation",
        ),
    )
    op.create_index(
        "ix_remediation_operations_ticket_id",
        "remediation_operations",
        ["ticket_id"],
    )
    op.create_index(
        "ix_remediation_operations_approval_id",
        "remediation_operations",
        ["approval_id"],
    )
    op.create_index(
        "ix_remediation_operations_runtime_epoch",
        "remediation_operations",
        ["runtime_epoch"],
    )
    op.create_index(
        "ix_remediation_operations_outcome",
        "remediation_operations",
        ["outcome"],
    )


def downgrade() -> None:
    op.drop_table("remediation_operations")
    op.drop_table("workflow_runs")
