"""video playback: what a browser needs to play a catalog video.

Revision ID: f3b5d7e9a135
Revises: e2a4c6d8f024
Create Date: 2026-12-07 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "f3b5d7e9a135"
down_revision: str | Sequence[str] | None = "e2a4c6d8f024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_images.video_playback`` (videos already there get it from the check)."""
    op.add_column("catalog_images", sa.Column("video_playback", sa.String(16), nullable=True))


def downgrade() -> None:
    """Drop ``catalog_images.video_playback``."""
    op.drop_column("catalog_images", "video_playback")
