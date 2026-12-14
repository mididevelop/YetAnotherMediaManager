"""collection slideshow: slideshow settings of a saved filter.

Revision ID: c6e8a0b2d468
Revises: b5d7f9a1c357
Create Date: 2026-12-14 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c6e8a0b2d468"
down_revision: str | Sequence[str] | None = "b5d7f9a1c357"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_collections.slideshow`` (empty: the browser's settings apply)."""
    op.add_column(
        "catalog_collections",
        sa.Column("slideshow", postgresql.JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    """Drop ``catalog_collections.slideshow``."""
    op.drop_column("catalog_collections", "slideshow")
