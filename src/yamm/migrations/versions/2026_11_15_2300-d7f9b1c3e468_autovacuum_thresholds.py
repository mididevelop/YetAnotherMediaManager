"""autovacuum thresholds: vacuum and analyse the large tables earlier.

PostgreSQL's defaults (vacuum after 20 %, analyse after 10 % changed rows) let a catalog
of 50 000 images take 5 000 new rows before the planner learns about them. The tables
that grow with the catalog get 5 % / 2 % instead; the settings are part of the table
(``pg_dump`` keeps them).

Revision ID: d7f9b1c3e468
Revises: c4e6a8b03d57
Create Date: 2026-11-15 23:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d7f9b1c3e468"
down_revision: str | Sequence[str] | None = "c4e6a8b03d57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "catalog_images",
    "catalog_image_tags",
    "image_embeddings",
    "image_clip_embeddings",
    "image_cluster_members",
)
OPTIONS = ("autovacuum_vacuum_scale_factor", "autovacuum_analyze_scale_factor")


def upgrade() -> None:
    """Lower the autovacuum scale factors of the large tables."""
    for table in TABLES:
        op.execute(
            f'ALTER TABLE "{table}" SET'
            " (autovacuum_vacuum_scale_factor = 0.05, autovacuum_analyze_scale_factor = 0.02)"
        )


def downgrade() -> None:
    """Return to the server's defaults."""
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" RESET ({", ".join(OPTIONS)})')
