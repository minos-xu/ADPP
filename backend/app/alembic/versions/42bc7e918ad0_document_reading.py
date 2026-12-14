"""Add document text snapshots and per-user reading state.

Revision ID: 42bc7e918ad0
Revises: 0d82bce56c19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "42bc7e918ad0"
down_revision = "0d82bce56c19"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_text",
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("text_revision", sa.String(64), nullable=False),
        sa.Column("canonical_text", sa.Text(), nullable=False),
        sa.Column("segments_json", JSONB(), nullable=False),
        sa.Column("text_status", sa.String(8), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("page_count", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["document.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "text_status IN ('ready', 'empty', 'failed')",
            name="ck_document_text_status",
        ),
    )
    op.create_table(
        "user_document",
        sa.Column("user_id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("is_pinned", sa.Boolean(), nullable=False),
        sa.Column("pinned_at", sa.DateTime(timezone=True)),
        sa.Column("last_opened_at", sa.DateTime(timezone=True)),
        sa.Column("last_position", JSONB()),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["document.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "is_pinned = (pinned_at IS NOT NULL)", name="ck_user_document_pin"
        ),
    )
    op.create_index("ix_user_document_document", "user_document", ["document_id"])
    op.create_index(
        "ix_user_document_recent", "user_document", ["user_id", "last_opened_at"]
    )
    op.create_index(
        "ix_user_document_pinned", "user_document", ["user_id", "pinned_at"]
    )


def downgrade() -> None:
    op.drop_table("user_document")
    op.drop_table("document_text")
