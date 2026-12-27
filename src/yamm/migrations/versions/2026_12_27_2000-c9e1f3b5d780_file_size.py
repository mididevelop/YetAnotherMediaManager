"""catalog_images.file_size: find and sort large files (``specs/dateigroesse.md``).

Revision ID: c9e1f3b5d780
Revises: b8d0f2a4c679
Create Date: 2026-12-27 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e1f3b5d780"
down_revision: str | Sequence[str] | None = "b8d0f2a4c679"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_images.file_size`` (a job measures the files already there)."""
    op.add_column("catalog_images", sa.Column("file_size", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """Drop ``catalog_images.file_size``."""
    op.drop_column("catalog_images", "file_size")
