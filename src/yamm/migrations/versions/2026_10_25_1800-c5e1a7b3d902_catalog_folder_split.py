"""catalog folder split: the option to split numbered folders in the folder view.

Revision ID: c5e1a7b3d902
Revises: a3c9e5f1b207
Create Date: 2026-10-25 18:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "c5e1a7b3d902"
down_revision: str | Sequence[str] | None = "a3c9e5f1b207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_info.folder_split`` (off)."""
    op.add_column(
        "catalog_info",
        sa.Column("folder_split", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Drop ``catalog_info.folder_split``."""
    op.drop_column("catalog_info", "folder_split")
