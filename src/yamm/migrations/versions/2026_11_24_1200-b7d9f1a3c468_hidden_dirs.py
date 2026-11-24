"""hidden folders: the folders a catalog's folder view does not show.

Revision ID: b7d9f1a3c468
Revises: a6c8e0f2b357
Create Date: 2026-11-24 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7d9f1a3c468"
down_revision: str | Sequence[str] | None = "a6c8e0f2b357"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_info.hidden_dirs`` (empty: every folder is shown)."""
    op.add_column(
        "catalog_info",
        sa.Column("hidden_dirs", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    """Drop ``catalog_info.hidden_dirs``."""
    op.drop_column("catalog_info", "hidden_dirs")
