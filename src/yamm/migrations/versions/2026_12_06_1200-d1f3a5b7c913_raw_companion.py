"""raw companion: the JPEG a camera wrote next to a RAW file belongs to its entry.

Revision ID: d1f3a5b7c913
Revises: c9e1f3a5b702
Create Date: 2026-12-06 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "d1f3a5b7c913"
down_revision: str | Sequence[str] | None = "c9e1f3a5b702"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_images.companion_path`` (unique where set)."""
    op.add_column("catalog_images", sa.Column("companion_path", sa.Text(), nullable=True))
    op.create_index(
        "uq_catalog_images_companion_path",
        "catalog_images",
        ["companion_path"],
        unique=True,
        postgresql_where=sa.text("companion_path IS NOT NULL"),
    )


def downgrade() -> None:
    """Drop ``catalog_images.companion_path``."""
    op.drop_index("uq_catalog_images_companion_path", table_name="catalog_images")
    op.drop_column("catalog_images", "companion_path")
