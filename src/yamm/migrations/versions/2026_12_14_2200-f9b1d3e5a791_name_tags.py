"""name tags: catalog type "Digital Art", names of artists, series and characters.

Revision ID: f9b1d3e5a791
Revises: e8a0c2d4f680
Create Date: 2026-12-14 22:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f9b1d3e5a791"
down_revision: str | Sequence[str] | None = "e8a0c2d4f680"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _checks(kinds: str, sources: str) -> None:
    op.drop_constraint("ck_catalog_info_kind", "catalog_info", type_="check")
    op.create_check_constraint("ck_catalog_info_kind", "catalog_info", f"kind IN ({kinds})")
    op.drop_constraint("ck_catalog_image_tags_source", "catalog_image_tags", type_="check")
    op.create_check_constraint(
        "ck_catalog_image_tags_source", "catalog_image_tags", f"source IN ({sources})"
    )


def upgrade() -> None:
    """Allow the new type and tag source; add the rules, names and given tags."""
    _checks("'generative', 'digital_art', 'photo', 'mixed'", "'darktable', 'user', 'name'")
    op.create_table(
        "catalog_name_rules",
        sa.Column("dir", sa.Text(), primary_key=True),
        sa.Column("levels", postgresql.ARRAY(sa.Text()), nullable=False),
    )
    op.create_table(
        "catalog_names",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("spellings", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("series_id", sa.Integer(), sa.ForeignKey("catalog_names.id", ondelete="CASCADE")),
        sa.Column("tag_path", sa.Text()),
        sa.Column("tag_id", sa.Integer(), sa.ForeignKey("catalog_tags.id", ondelete="SET NULL")),
        sa.Column("state", sa.String(16), nullable=False, server_default="proposed"),
        sa.Column("anywhere", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("similar", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("images", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("elsewhere", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unsure", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "kind IN ('artist', 'series', 'character', 'other')", name="ck_catalog_names_kind"
        ),
        sa.CheckConstraint(
            "state IN ('proposed', 'approved', 'ignored')", name="ck_catalog_names_state"
        ),
    )
    op.create_index("ix_catalog_names_series_id", "catalog_names", ["series_id"])
    op.create_index("ix_catalog_names_tag_id", "catalog_names", ["tag_id"])
    op.create_table(
        "catalog_name_tags",
        sa.Column(
            "image_id",
            sa.Integer(),
            sa.ForeignKey("catalog_images.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            sa.Integer(),
            sa.ForeignKey("catalog_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_catalog_name_tags_tag_id", "catalog_name_tags", ["tag_id"])


def downgrade() -> None:
    """Drop the names and the tags they gave; "Digital Art" becomes "Gemischt"."""
    op.drop_table("catalog_name_tags")
    op.drop_table("catalog_names")
    op.drop_table("catalog_name_rules")
    op.execute("DELETE FROM catalog_image_tags WHERE source = 'name'")
    op.execute("UPDATE catalog_info SET kind = 'mixed' WHERE kind = 'digital_art'")
    _checks("'generative', 'photo', 'mixed'", "'darktable', 'user'")
