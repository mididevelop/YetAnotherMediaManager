"""topic name suggestions: names the image model proposed for a topic.

Revision ID: e8a0c2d4f680
Revises: d7f9b1c3e579
Create Date: 2026-12-14 20:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8a0c2d4f680"
down_revision: str | Sequence[str] | None = "d7f9b1c3e579"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``image_clusters.suggestions`` (best first, empty: none)."""
    op.add_column(
        "image_clusters",
        sa.Column("suggestions", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    """Drop the suggested names."""
    op.drop_column("image_clusters", "suggestions")
