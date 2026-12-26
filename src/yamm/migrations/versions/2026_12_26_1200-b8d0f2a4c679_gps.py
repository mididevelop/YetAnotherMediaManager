"""catalog_images.gps_*: where an image was taken (``specs/gps.md``).

Revision ID: b8d0f2a4c679
Revises: a7c9e1f3b568
Create Date: 2026-12-26 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d0f2a4c679"
down_revision: str | Sequence[str] | None = "a7c9e1f3b568"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add latitude, longitude, altitude and their source (empty: never read)."""
    op.add_column("catalog_images", sa.Column("gps_latitude", sa.Float(), nullable=True))
    op.add_column("catalog_images", sa.Column("gps_longitude", sa.Float(), nullable=True))
    op.add_column("catalog_images", sa.Column("gps_altitude", sa.Float(), nullable=True))
    op.add_column("catalog_images", sa.Column("gps_source", sa.String(16), nullable=True))
    op.create_check_constraint(
        "ck_catalog_images_gps_range",
        "catalog_images",
        "gps_latitude BETWEEN -90 AND 90 AND gps_longitude BETWEEN -180 AND 180",
    )
    op.create_check_constraint(
        "ck_catalog_images_gps_pair",
        "catalog_images",
        "(gps_latitude IS NULL) = (gps_longitude IS NULL)",
    )
    op.create_index(
        "ix_catalog_images_gps",
        "catalog_images",
        ["gps_latitude", "gps_longitude"],
        postgresql_where=sa.text("gps_latitude IS NOT NULL"),
    )


def downgrade() -> None:
    """Drop the position columns."""
    op.drop_index("ix_catalog_images_gps", table_name="catalog_images")
    op.drop_constraint("ck_catalog_images_gps_pair", "catalog_images", type_="check")
    op.drop_constraint("ck_catalog_images_gps_range", "catalog_images", type_="check")
    for name in ("gps_source", "gps_altitude", "gps_longitude", "gps_latitude"):
        op.drop_column("catalog_images", name)
