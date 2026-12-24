"""catalog_images.poster_time: the poster frame of a video chosen by hand.

Revision ID: a7c9e1f3b568
Revises: f6b8d0e2a457
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c9e1f3b568"
down_revision: str | Sequence[str] | None = "f6b8d0e2a457"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_images.poster_time`` (empty: the poster frame is chosen by itself)."""
    op.add_column("catalog_images", sa.Column("poster_time", sa.Float(), nullable=True))


def downgrade() -> None:
    """Drop ``catalog_images.poster_time``."""
    op.drop_column("catalog_images", "poster_time")
