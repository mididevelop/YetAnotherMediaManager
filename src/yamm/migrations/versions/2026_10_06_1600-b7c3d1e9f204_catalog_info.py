"""catalog info: name, colour and options of the catalog stored in a database.

Revision ID: b7c3d1e9f204
Revises: 45457a8cb5b1
Create Date: 2026-10-06 16:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "b7c3d1e9f204"
down_revision: str | Sequence[str] | None = "45457a8cb5b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``catalog_info`` with its single row (existing databases become "Standard")."""
    op.create_table(
        "catalog_info",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("color", sa.String(length=16), nullable=True),
        sa.Column("protect_files", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_catalog_info_single_row"),
    )
    op.execute("INSERT INTO catalog_info (id, name, protect_files) VALUES (1, 'Standard', false)")


def downgrade() -> None:
    """Drop ``catalog_info``."""
    op.drop_table("catalog_info")
