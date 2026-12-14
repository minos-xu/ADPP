"""Add transactional RAG document chunks and separate index status."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, REAL

revision = "f6c3a90b21d4"
down_revision = "ab1204e5f670"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document",
        sa.Column(
            "rag_index_status",
            sa.String(16),
            server_default="not_indexed",
            nullable=False,
        ),
    )
    op.add_column("document", sa.Column("rag_index_error", sa.Text()))
    op.add_column(
        "document",
        sa.Column(
            "rag_index_truncated",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.alter_column("document", "rag_index_status", server_default=None)
    op.alter_column("document", "rag_index_truncated", server_default=None)
    op.create_check_constraint(
        "ck_document_rag_index_status",
        "document",
        "rag_index_status IN ('not_indexed', 'ready', 'failed')",
    )
    op.create_unique_constraint("uq_document_id_owner", "document", ["id", "owner_id"])
    op.create_table(
        "document_chunk",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("embedding_model", sa.String(215), nullable=False),
        sa.Column("embedding", ARRAY(REAL()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id", "owner_id"],
            ["document.id", "document.owner_id"],
            name="fk_chunk_document_owner",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "document_id", "chunk_index", name="uq_chunk_document_index"
        ),
        sa.CheckConstraint(
            "chunk_index >= 0 AND start_offset >= 0 AND end_offset > start_offset",
            name="ck_chunk_offsets",
        ),
    )
    op.create_index(
        "ix_chunk_owner_model", "document_chunk", ["owner_id", "embedding_model"]
    )


def downgrade() -> None:
    op.drop_table("document_chunk")
    op.drop_constraint("uq_document_id_owner", "document", type_="unique")
    op.drop_constraint("ck_document_rag_index_status", "document", type_="check")
    op.drop_column("document", "rag_index_truncated")
    op.drop_column("document", "rag_index_error")
    op.drop_column("document", "rag_index_status")
