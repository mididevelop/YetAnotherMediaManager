"""prompt_phrase_embeddings: SigLIP vectors of prompt phrases (prompt coverage).

Revision ID: d4f6b8c0e235
Revises: c3e5a7b9d124
Create Date: 2026-12-18 18:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision: str = "d4f6b8c0e235"
down_revision: str | Sequence[str] | None = "c3e5a7b9d124"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``prompt_phrase_embeddings``."""
    op.create_table(
        "prompt_phrase_embeddings",
        sa.Column("phrase", sa.Text(), primary_key=True),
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
    """Drop the phrase vectors."""
    op.drop_table("prompt_phrase_embeddings")
