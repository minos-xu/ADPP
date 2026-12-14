"""Add public/private document visibility and protect document ownership.

Revision ID: 0d82bce56c19
Revises: f6c3a90b21d4
"""

import sqlalchemy as sa
from alembic import op

revision = "0d82bce56c19"
down_revision = "f6c3a90b21d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document",
        sa.Column(
            "visibility", sa.String(length=7), nullable=False, server_default="private"
        ),
    )
    op.create_check_constraint(
        "ck_document_visibility", "document", "visibility IN ('private', 'public')"
    )
    op.create_index(
        "ix_document_visibility_created_id",
        "document",
        ["visibility", "created_at", "id"],
    )
    op.drop_constraint("document_owner_id_fkey", "document", type_="foreignkey")
    op.create_foreign_key(
        "document_owner_id_fkey",
        "document",
        "user",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    # Downgrade changes the access model and would discard public visibility.
    op.execute(
        """DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM document WHERE visibility = 'public') THEN
                RAISE EXCEPTION 'Resolve public documents before downgrading document visibility.';
            END IF;
        END $$"""
    )
    op.drop_constraint("document_owner_id_fkey", "document", type_="foreignkey")
    op.create_foreign_key(
        "document_owner_id_fkey",
        "document",
        "user",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_index("ix_document_visibility_created_id", table_name="document")
    op.drop_constraint("ck_document_visibility", "document", type_="check")
    op.drop_column("document", "visibility")
