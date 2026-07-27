"""Add the transactional deterministic simulator snapshot.

Revision ID: 0003_durable_simulator_state
Revises: 0002_durable_workflow_runs
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_durable_simulator_state"
down_revision: str | None = "0002_durable_workflow_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulator_states",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("runtime_epoch", sa.Uuid(), nullable=False, unique=True),
        sa.Column("state_revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "schema_version = 1",
            name="ck_simulator_states_schema_version",
        ),
        sa.CheckConstraint(
            "state_revision >= 0",
            name="ck_simulator_states_revision",
        ),
    )


def downgrade() -> None:
    op.drop_table("simulator_states")
