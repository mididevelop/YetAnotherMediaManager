"""catalog undo: changes to catalog images that can be taken back.

``catalog_undo`` lists edits, tag changes, pastes and removals from the catalog;
``catalog_undo_items`` keeps the state of each image before (and after) the change.

Revision ID: b5d7f9a1c357
Revises: a4c6e8f0b246
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b5d7f9a1c357"
down_revision: str | Sequence[str] | None = "a4c6e8f0b246"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``catalog_undo`` and ``catalog_undo_items``."""
    op.create_table(
        "catalog_undo",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("undo_group", sa.String(length=64), nullable=True),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("images", sa.Integer(), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("undo_group"),
    )
    op.create_index("ix_catalog_undo_created_at", "catalog_undo", ["created_at"])
    op.create_table(
        "catalog_undo_items",
        sa.Column("undo_id", sa.BigInteger(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(["undo_id"], ["catalog_undo.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("undo_id", "image_id"),
    )


def downgrade() -> None:
    """Drop both tables."""
    op.drop_table("catalog_undo_items")
    op.drop_index("ix_catalog_undo_created_at", table_name="catalog_undo")
    op.drop_table("catalog_undo")
