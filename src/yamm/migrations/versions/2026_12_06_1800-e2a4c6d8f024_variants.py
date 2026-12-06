"""variants: folders and image groups whose images are no duplicates of each other.

Revision ID: e2a4c6d8f024
Revises: d1f3a5b7c913
Create Date: 2026-12-06 18:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e2a4c6d8f024"
down_revision: str | Sequence[str] | None = "d1f3a5b7c913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_info.variant_dirs`` and the table ``catalog_variants``."""
    op.add_column(
        "catalog_info",
        sa.Column("variant_dirs", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )
    op.execute(sa.schema.CreateSequence(sa.Sequence("catalog_variant_group_seq")))
    op.create_table(
        "catalog_variants",
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["image_id"], ["catalog_images.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("image_id"),
    )
    op.create_index(
        op.f("ix_catalog_variants_group_id"), "catalog_variants", ["group_id"], unique=False
    )


def downgrade() -> None:
    """Drop ``catalog_variants`` and ``catalog_info.variant_dirs``."""
    op.drop_index(op.f("ix_catalog_variants_group_id"), table_name="catalog_variants")
    op.drop_table("catalog_variants")
    op.execute(sa.schema.DropSequence(sa.Sequence("catalog_variant_group_seq")))
    op.drop_column("catalog_info", "variant_dirs")
