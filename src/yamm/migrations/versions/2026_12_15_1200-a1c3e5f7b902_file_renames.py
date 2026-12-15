"""file renames: runs of renaming files to one scheme and the old names.

Revision ID: a1c3e5f7b902
Revises: f9b1d3e5a791
Create Date: 2026-12-15 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a1c3e5f7b902"
down_revision: str | Sequence[str] | None = "f9b1d3e5a791"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_rename_runs`` and ``catalog_renames``."""
    op.create_table(
        "catalog_rename_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("images", sa.Integer(), nullable=False),
        sa.Column("files", sa.Integer(), nullable=False),
        sa.Column("reverted_at", sa.DateTime(timezone=True)),
        sa.Column("result", postgresql.JSONB()),
    )
    op.create_index("ix_catalog_rename_runs_created_at", "catalog_rename_runs", ["created_at"])
    op.create_table(
        "catalog_renames",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "run_id",
            sa.BigInteger(),
            sa.ForeignKey("catalog_rename_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "image_id", sa.Integer(), sa.ForeignKey("catalog_images.id", ondelete="SET NULL")
        ),
        sa.Column("old_path", sa.Text(), nullable=False),
        sa.Column("new_path", sa.Text(), nullable=False),
    )
    op.create_index("ix_catalog_renames_run_id", "catalog_renames", ["run_id"])
    op.create_index("ix_catalog_renames_image_id", "catalog_renames", ["image_id"])


def downgrade() -> None:
    """Drop the renames (the files keep their new names)."""
    op.drop_table("catalog_renames")
    op.drop_table("catalog_rename_runs")
