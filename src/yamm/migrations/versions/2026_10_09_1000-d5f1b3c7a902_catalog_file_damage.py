"""catalog file damage: truncated or unreadable image files.

Revision ID: d5f1b3c7a902
Revises: c4e8a2f61d35
Create Date: 2026-10-09 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "d5f1b3c7a902"
down_revision: str | Sequence[str] | None = "c4e8a2f61d35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the damage state and Pillow's message of a catalog image's file."""
    op.add_column("catalog_images", sa.Column("file_damage", sa.String(16), nullable=True))
    op.add_column("catalog_images", sa.Column("file_error", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop the damage columns (the next check finds the damaged files again)."""
    op.drop_column("catalog_images", "file_error")
    op.drop_column("catalog_images", "file_damage")
