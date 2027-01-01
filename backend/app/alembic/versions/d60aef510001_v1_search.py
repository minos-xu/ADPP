"""Nullable vector supports old writers during a rolling upgrade."""

from alembic import op
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "d60aef510001"
down_revision = "c5a2d90e5f17"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("document_chunk", Column("search_tsv", TSVECTOR(), nullable=True))
    op.create_index(
        "ix_chunk_search_tsv", "document_chunk", ["search_tsv"], postgresql_using="gin"
    )


def downgrade():
    op.drop_index("ix_chunk_search_tsv", table_name="document_chunk")
    op.drop_column("document_chunk", "search_tsv")
