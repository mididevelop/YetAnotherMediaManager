"""catalog watch folders: folders checked regularly for new images.

Revision ID: a3c9e5f1b207
Revises: 4979f4e44d0a
Create Date: 2026-10-25 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "a3c9e5f1b207"
down_revision: str | Sequence[str] | None = "4979f4e44d0a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``catalog_watch_folders`` and ``catalog_removed_files``."""
    op.create_table(
        "catalog_watch_folders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("recursive", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("found", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("path"),
    )
    op.create_table(
        "catalog_removed_files",
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column(
            "removed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("path"),
    )


def downgrade() -> None:
    """Drop both tables."""
    op.drop_table("catalog_removed_files")
    op.drop_table("catalog_watch_folders")
