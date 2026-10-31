"""catalog videos: media type and duration of catalog images.

Revision ID: e4a9c2d7b158
Revises: d8f2b4c6e013
Create Date: 2026-10-26 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "e4a9c2d7b158"
down_revision: str | Sequence[str] | None = "d8f2b4c6e013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_images.media_type`` (all existing rows are images) and ``duration``."""
    op.add_column(
        "catalog_images",
        sa.Column("media_type", sa.String(8), nullable=False, server_default="image"),
    )
    op.add_column("catalog_images", sa.Column("duration", sa.Float(), nullable=True))


def downgrade() -> None:
    """Drop ``catalog_images.media_type`` and ``catalog_images.duration``."""
    op.drop_column("catalog_images", "duration")
    op.drop_column("catalog_images", "media_type")
