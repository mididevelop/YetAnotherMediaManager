"""image clip embeddings: SigLIP vectors of catalog images for the semantic search.

Revision ID: 4979f4e44d0a
Revises: e7a4c2d9b815
Create Date: 2026-10-17 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "4979f4e44d0a"
down_revision: str | Sequence[str] | None = "e7a4c2d9b815"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``image_clip_embeddings`` (one row per catalog image) and its HNSW index."""
    op.create_table(
        "image_clip_embeddings",
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=768), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["image_id"], ["catalog_images.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("image_id"),
    )
    op.create_index(
        "ix_image_clip_embeddings_embedding_hnsw",
        "image_clip_embeddings",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Drop the semantic search's embeddings."""
    op.drop_index("ix_image_clip_embeddings_embedding_hnsw", table_name="image_clip_embeddings")
    op.drop_table("image_clip_embeddings")
