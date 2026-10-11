"""catalog series: stacks of nearly equal images (burst shots, AI batches).

Revision ID: e7a4c2d9b815
Revises: d5f1b3c7a902
Create Date: 2026-10-11 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "e7a4c2d9b815"
down_revision: str | Sequence[str] | None = "d5f1b3c7a902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("camera", "ai_batch", "ai_variation", "similar", "manual", "darktable")


def upgrade() -> None:
    """Create ``catalog_series`` and the series columns of the catalog images."""
    op.create_table(
        "catalog_series",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("cover_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN (" + ", ".join(f"'{k}'" for k in KINDS) + ")",
            name="ck_catalog_series_kind",
        ),
        sa.ForeignKeyConstraint(["cover_id"], ["catalog_images.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column("catalog_images", sa.Column("series_id", sa.Integer(), nullable=True))
    op.add_column("catalog_images", sa.Column("series_pos", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "catalog_images_series_id_fkey",
        "catalog_images",
        "catalog_series",
        ["series_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_catalog_images_series_id", "catalog_images", ["series_id"])


def downgrade() -> None:
    """Drop the series (the images stay)."""
    op.drop_index("ix_catalog_images_series_id", table_name="catalog_images")
    op.drop_constraint("catalog_images_series_id_fkey", "catalog_images", type_="foreignkey")
    op.drop_column("catalog_images", "series_pos")
    op.drop_column("catalog_images", "series_id")
    op.drop_table("catalog_series")
