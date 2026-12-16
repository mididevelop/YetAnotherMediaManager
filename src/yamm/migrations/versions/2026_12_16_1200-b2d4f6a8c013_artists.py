"""artists: cover image and pinning of the artists of the overview.

Revision ID: b2d4f6a8c013
Revises: a1c3e5f7b902
Create Date: 2026-12-16 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "b2d4f6a8c013"
down_revision: str | Sequence[str] | None = "a1c3e5f7b902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_artists``."""
    op.create_table(
        "catalog_artists",
        sa.Column(
            "tag_id",
            sa.Integer(),
            sa.ForeignKey("catalog_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "cover_id", sa.Integer(), sa.ForeignKey("catalog_images.id", ondelete="SET NULL")
        ),
        sa.Column("pinned_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    """Drop the covers and pins of the artists."""
    op.drop_table("catalog_artists")
