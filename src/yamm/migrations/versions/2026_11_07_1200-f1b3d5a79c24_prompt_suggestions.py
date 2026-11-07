"""prompt suggestions: prompts converted for other generators, stored beside the image.

Revision ID: f1b3d5a79c24
Revises: e4a9c2d7b158
Create Date: 2026-11-07 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "f1b3d5a79c24"
down_revision: str | Sequence[str] | None = "e4a9c2d7b158"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``prompt_suggestions`` (one row per image and target)."""
    op.create_table(
        "prompt_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "image_id",
            sa.Integer(),
            sa.ForeignKey("catalog_images.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("prompt_id", sa.Integer(), sa.ForeignKey("prompts.id", ondelete="SET NULL")),
        sa.Column("target", sa.String(16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("negative", sa.Text()),
        sa.Column("notes", sa.Text()),
        sa.Column("model", sa.String(255)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("image_id", "target"),
    )
    op.create_index("ix_prompt_suggestions_image_id", "prompt_suggestions", ["image_id"])


def downgrade() -> None:
    """Drop ``prompt_suggestions``."""
    op.drop_index("ix_prompt_suggestions_image_id", table_name="prompt_suggestions")
    op.drop_table("prompt_suggestions")
