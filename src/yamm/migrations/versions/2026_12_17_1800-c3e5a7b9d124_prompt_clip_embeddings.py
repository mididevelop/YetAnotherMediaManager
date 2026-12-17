"""prompt_clip_embeddings: SigLIP vectors of the prompt texts (how well images fit them).

Revision ID: c3e5a7b9d124
Revises: b2d4f6a8c013
Create Date: 2026-12-17 18:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision: str = "c3e5a7b9d124"
down_revision: str | Sequence[str] | None = "b2d4f6a8c013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``prompt_clip_embeddings``."""
    op.create_table(
        "prompt_clip_embeddings",
        sa.Column("effective_hash", sa.String(40), primary_key=True),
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
    """Drop the prompt vectors."""
    op.drop_table("prompt_clip_embeddings")
