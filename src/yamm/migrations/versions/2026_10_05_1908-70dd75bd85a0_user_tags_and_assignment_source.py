"""user tags and assignment source.

Revision ID: 70dd75bd85a0
Revises: adcb283d7c40
Create Date: 2026-10-05 19:08:26.782801
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "70dd75bd85a0"
down_revision: str | Sequence[str] | None = "adcb283d7c40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "catalog_tags",
        sa.Column("user_created", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "catalog_image_tags",
        sa.Column("source", sa.String(length=16), server_default="darktable", nullable=False),
    )
    op.drop_constraint("catalog_image_tags_pkey", "catalog_image_tags", type_="primary")
    op.create_primary_key(
        "catalog_image_tags_pkey", "catalog_image_tags", ["image_id", "tag_id", "source"]
    )
    op.create_check_constraint(
        "ck_catalog_image_tags_source", "catalog_image_tags", "source IN ('darktable', 'user')"
    )


def downgrade() -> None:
    """Downgrade schema (drops all tags and assignments made in YAMM)."""
    op.execute("DELETE FROM catalog_image_tags WHERE source = 'user'")
    op.execute("DELETE FROM catalog_tags WHERE user_created AND darktable_id IS NULL")
    op.drop_constraint("ck_catalog_image_tags_source", "catalog_image_tags", type_="check")
    op.drop_constraint("catalog_image_tags_pkey", "catalog_image_tags", type_="primary")
    op.create_primary_key("catalog_image_tags_pkey", "catalog_image_tags", ["image_id", "tag_id"])
    op.drop_column("catalog_image_tags", "source")
    op.drop_column("catalog_tags", "user_created")
