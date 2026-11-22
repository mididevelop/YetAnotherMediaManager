"""cluster renamed: topics keep a name chosen by the user.

``image_clusters.renamed`` marks a name given by hand; a rebuild hands it on to the new
topic with mostly the same images instead of naming that one from its tags.

Revision ID: a6c8e0f2b357
Revises: f3b5d7e9a124
Create Date: 2026-11-22 14:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "a6c8e0f2b357"
down_revision: str | Sequence[str] | None = "f3b5d7e9a124"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``image_clusters.renamed``."""
    op.add_column(
        "image_clusters",
        sa.Column("renamed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    """Drop ``image_clusters.renamed``."""
    op.drop_column("image_clusters", "renamed")
