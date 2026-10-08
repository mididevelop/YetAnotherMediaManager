"""upscaled originals: a catalog image may point to its upscaled file.

Revision ID: c4e8a2f61d35
Revises: b7c3d1e9f204
Create Date: 2026-10-08 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a2f61d35"
down_revision: str | Sequence[str] | None = "b7c3d1e9f204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the original file (path and size) of images switched to an upscaled file."""
    op.add_column("catalog_images", sa.Column("original_path", sa.String(4096), nullable=True))
    op.add_column("catalog_images", sa.Column("original_width", sa.Integer(), nullable=True))
    op.add_column("catalog_images", sa.Column("original_height", sa.Integer(), nullable=True))
    op.create_index(
        "ix_catalog_images_original_path", "catalog_images", ["original_path"], unique=False
    )


def downgrade() -> None:
    """Drop the original columns (switched images keep pointing at the upscaled file)."""
    op.drop_index("ix_catalog_images_original_path", table_name="catalog_images")
    op.drop_column("catalog_images", "original_height")
    op.drop_column("catalog_images", "original_width")
    op.drop_column("catalog_images", "original_path")
