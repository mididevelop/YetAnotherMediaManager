"""prompt_variant_embeddings: SigLIP vectors of prompts with the alternatives shown.

Revision ID: e5a7c9d1f346
Revises: d4f6b8c0e235
Create Date: 2026-12-18 20:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision: str = "e5a7c9d1f346"
down_revision: str | Sequence[str] | None = "d4f6b8c0e235"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``prompt_variant_embeddings``."""
    op.create_table(
        "prompt_variant_embeddings",
        sa.Column("text_hash", sa.String(64), primary_key=True),
        sa.Column("embedding", pgvector.sqlalchemy.HALFVEC(768), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Drop the vectors of the realised prompts."""
    op.drop_table("prompt_variant_embeddings")
