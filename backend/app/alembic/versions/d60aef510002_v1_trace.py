"""Separate enriched traces from the strict legacy history payload."""

from alembic import op
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB

revision = "d60aef510002"
down_revision = "d60aef510001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent_run", Column("trace_v1_json", JSONB(), nullable=True))


def downgrade():
    op.drop_column("agent_run", "trace_v1_json")
