"""prompt_suggestions.details: how a converted prompt was made and its generator values.

Revision ID: f6b8d0e2a457
Revises: e5a7c9d1f346
Create Date: 2026-12-19 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f6b8d0e2a457"
down_revision: str | Sequence[str] | None = "e5a7c9d1f346"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``prompt_suggestions.details`` (empty for proposals made before)."""
    op.add_column("prompt_suggestions", sa.Column("details", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    """Drop ``prompt_suggestions.details``."""
    op.drop_column("prompt_suggestions", "details")
