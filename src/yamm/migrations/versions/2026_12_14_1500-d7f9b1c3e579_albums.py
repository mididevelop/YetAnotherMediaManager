"""albums: collections that are a list of images in an order of their own.

Revision ID: d7f9b1c3e579
Revises: c6e8a0b2d468
Create Date: 2026-12-14 15:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "d7f9b1c3e579"
down_revision: str | Sequence[str] | None = "c6e8a0b2d468"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``catalog_collections.kind`` and the table ``catalog_collection_images``."""
    op.add_column(
        "catalog_collections",
        sa.Column("kind", sa.String(16), nullable=False, server_default="filter"),
    )
    op.create_check_constraint(
        "ck_catalog_collections_kind", "catalog_collections", "kind IN ('filter', 'album')"
    )
    op.create_table(
        "catalog_collection_images",
        sa.Column("collection_id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column("pos", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["collection_id"], ["catalog_collections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["image_id"], ["catalog_images.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("collection_id", "image_id"),
    )
    op.create_index(
        "ix_catalog_collection_images_pos", "catalog_collection_images", ["collection_id", "pos"]
    )
    op.create_index(
        op.f("ix_catalog_collection_images_image_id"), "catalog_collection_images", ["image_id"]
    )


def downgrade() -> None:
    """Drop the albums, their table and ``catalog_collections.kind``."""
    op.drop_table("catalog_collection_images")
    op.execute("DELETE FROM catalog_collections WHERE kind = 'album'")
    op.drop_constraint("ck_catalog_collections_kind", "catalog_collections", type_="check")
    op.drop_column("catalog_collections", "kind")
