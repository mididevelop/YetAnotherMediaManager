"""tag proposals: tags the vision-language model chose for images.

Revision ID: b3d5f7a92c46
Revises: a2c4e6f81b35
Create Date: 2026-11-07 18:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "b3d5f7a92c46"
down_revision: str | Sequence[str] | None = "a2c4e6f81b35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``tag_proposals`` (one row per image and proposed tag)."""
    op.create_table(
        "tag_proposals",
        sa.Column(
            "image_id",
            sa.Integer(),
            sa.ForeignKey("catalog_images.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            sa.Integer(),
            sa.ForeignKey("catalog_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model", sa.String(255)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_tag_proposals_tag_id", "tag_proposals", ["tag_id"])


def downgrade() -> None:
    """Drop ``tag_proposals``."""
    op.drop_index("ix_tag_proposals_tag_id", table_name="tag_proposals")
    op.drop_table("tag_proposals")
