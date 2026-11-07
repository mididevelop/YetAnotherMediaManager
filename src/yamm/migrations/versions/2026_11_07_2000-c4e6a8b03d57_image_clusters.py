"""image clusters: topics found by clustering the SigLIP vectors.

Revision ID: c4e6a8b03d57
Revises: b3d5f7a92c46
Create Date: 2026-11-07 20:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "c4e6a8b03d57"
down_revision: str | Sequence[str] | None = "b3d5f7a92c46"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``image_clusters`` and ``image_cluster_members``."""
    op.create_table(
        "image_clusters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column(
            "cover_id", sa.Integer(), sa.ForeignKey("catalog_images.id", ondelete="SET NULL")
        ),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "image_cluster_members",
        sa.Column(
            "image_id",
            sa.Integer(),
            sa.ForeignKey("catalog_images.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "cluster_id",
            sa.Integer(),
            sa.ForeignKey("image_clusters.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_image_cluster_members_cluster_id", "image_cluster_members", ["cluster_id"])


def downgrade() -> None:
    """Drop both tables."""
    op.drop_index("ix_image_cluster_members_cluster_id", table_name="image_cluster_members")
    op.drop_table("image_cluster_members")
    op.drop_table("image_clusters")
