"""catalog maintenance: a schedule per catalog and the outcome of its last run.

Revision ID: e2a4c6d8f913
Revises: d7f9b1c3e468
Create Date: 2026-11-16 09:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e2a4c6d8f913"
down_revision: str | Sequence[str] | None = "d7f9b1c3e468"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the maintenance schedule (every 7 days from 3 o'clock) and its last run."""
    op.add_column(
        "catalog_info",
        sa.Column("maintenance_days", sa.Integer(), nullable=False, server_default="7"),
    )
    op.add_column(
        "catalog_info",
        sa.Column("maintenance_hour", sa.SmallInteger(), nullable=False, server_default="3"),
    )
    op.add_column(
        "catalog_info", sa.Column("maintenance_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "catalog_info",
        sa.Column("maintenance_result", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    """Drop the maintenance columns of ``catalog_info``."""
    for column in ("maintenance_result", "maintenance_at", "maintenance_hour", "maintenance_days"):
        op.drop_column("catalog_info", column)
