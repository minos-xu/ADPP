"""Add private, bounded agent run history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c5a2d90e5f17"
down_revision = "b7a2d91e0c64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_run",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(6), nullable=False),
        sa.Column("query", sa.String(500), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("scope_json", JSONB, nullable=False),
        sa.Column("sources_json", JSONB, nullable=False),
        sa.Column("result_json", JSONB, nullable=False),
        sa.Column("trace_json", JSONB, nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("tool_call_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("mode IN ('search', 'locate')", name="ck_agent_run_mode"),
    )
    op.create_index(
        "ix_agent_run_owner_created_id", "agent_run", ["owner_id", "created_at", "id"]
    )


def downgrade() -> None:
    op.drop_table("agent_run")
