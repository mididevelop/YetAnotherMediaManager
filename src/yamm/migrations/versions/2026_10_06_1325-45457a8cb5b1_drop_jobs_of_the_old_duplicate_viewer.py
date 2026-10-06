"""drop jobs of the old duplicate viewer.

Revision ID: 45457a8cb5b1
Revises: 6fe4e4be05cb
Create Date: 2026-10-06 13:25:07.050190
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa  # noqa: F401
from alembic import op  # noqa: F401

revision: str = "45457a8cb5b1"
down_revision: str | Sequence[str] | None = "6fe4e4be05cb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Delete the jobs of the former duplicate viewer app (scans run in the thumbnail viewer)."""
    op.execute("DELETE FROM jobs WHERE app = 'duplicate_viewer'")


def downgrade() -> None:
    """Nothing to restore: the deleted rows were only a job history."""
