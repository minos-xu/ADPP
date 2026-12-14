"""Add private notes and verified index locations.

Revision ID: b7a2d91e0c64
Revises: 42bc7e918ad0
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "b7a2d91e0c64"
down_revision = "42bc7e918ad0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_note",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("selected_text", sa.Text(), nullable=False),
        sa.Column("note_content", sa.Text(), nullable=False),
        sa.Column("anchor_json", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["document.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "char_length(selected_text) BETWEEN 1 AND 2000",
            name="ck_document_note_selected_text",
        ),
        sa.CheckConstraint(
            "char_length(note_content) BETWEEN 1 AND 8000",
            name="ck_document_note_content",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(anchor_json) = 'object'", name="ck_document_note_anchor"
        ),
    )
    op.create_index(
        "ix_document_note_owner_document_created",
        "document_note",
        ["owner_id", "document_id", "created_at", "id"],
    )
    op.create_index("ix_document_note_document", "document_note", ["document_id"])
    op.add_column(
        "document",
        sa.Column(
            "index_generation", sa.BigInteger(), nullable=False, server_default="0"
        ),
    )
    op.create_check_constraint(
        "ck_document_index_generation", "document", "index_generation >= 0"
    )
    op.add_column("document_chunk", sa.Column("text_revision", sa.String(64)))
    op.add_column("document_chunk", sa.Column("segment_id", sa.String(120)))
    op.create_check_constraint(
        "ck_chunk_location_pair",
        "document_chunk",
        "(text_revision IS NULL) = (segment_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_chunk_location_pair", "document_chunk", type_="check")
    op.drop_column("document_chunk", "segment_id")
    op.drop_column("document_chunk", "text_revision")
    op.drop_constraint("ck_document_index_generation", "document", type_="check")
    op.drop_column("document", "index_generation")
    op.drop_table("document_note")
