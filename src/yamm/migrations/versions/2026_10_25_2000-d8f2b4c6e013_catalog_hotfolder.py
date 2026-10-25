"""catalog hotfolder: unpack archives of a watched ``hotfolder``; images per folder.

Revision ID: d8f2b4c6e013
Revises: c5e1a7b3d902
Create Date: 2026-10-25 20:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "d8f2b4c6e013"
down_revision: str | Sequence[str] | None = "c5e1a7b3d902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_info.hotfolder`` (off) and ``catalog_info.folder_limit`` (2500)."""
    op.add_column(
        "catalog_info",
        sa.Column("hotfolder", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "catalog_info",
        sa.Column("folder_limit", sa.Integer(), nullable=False, server_default="2500"),
    )


def downgrade() -> None:
    """Drop ``catalog_info.hotfolder`` and ``catalog_info.folder_limit``."""
    op.drop_column("catalog_info", "folder_limit")
    op.drop_column("catalog_info", "hotfolder")
