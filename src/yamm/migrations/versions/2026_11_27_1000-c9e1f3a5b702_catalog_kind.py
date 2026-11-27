"""catalog kind: the type of a catalog (generated images, photography, mixed).

Revision ID: c9e1f3a5b702
Revises: b7d9f1a3c468
Create Date: 2026-11-27 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "c9e1f3a5b702"
down_revision: str | Sequence[str] | None = "b7d9f1a3c468"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_info.kind`` (``mixed``: existing catalogs keep every feature)."""
    op.add_column(
        "catalog_info",
        sa.Column("kind", sa.Text(), nullable=False, server_default="mixed"),
    )
    op.create_check_constraint(
        "ck_catalog_info_kind", "catalog_info", "kind IN ('generative', 'photo', 'mixed')"
    )


def downgrade() -> None:
    """Drop ``catalog_info.kind``."""
    op.drop_constraint("ck_catalog_info_kind", "catalog_info", type_="check")
    op.drop_column("catalog_info", "kind")
