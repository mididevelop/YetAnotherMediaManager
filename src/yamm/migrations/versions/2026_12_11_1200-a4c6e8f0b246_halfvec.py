"""halfvec: the embeddings in half precision, their HNSW indexes rebuilt.

Both vector columns become ``halfvec`` (2 bytes a dimension instead of 4): tables and
HNSW indexes take about half the room (largest test catalog: CNN 1.4 GB → 0.6 GB,
SigLIP 0.6 GB → 0.26 GB) and the indexes build faster. Cosine distances change by at most
0.0002, no duplicate pair (≤ 0.05) changed sides in a comparison on two catalogs, and the
recall of the indexes dropped by at most half a percentage point.

An HNSW index cannot change its operator class, so each one is dropped, its column
converted (a table rewrite) and the index built again with ``halfvec_cosine_ops`` and the
same parameters. A fresh index has no dead entries: the churn counter of the table starts
over. Restoring an older backup runs this migration too (``yamm-restore``).

Revision ID: a4c6e8f0b246
Revises: f3b5d7e9a135
Create Date: 2026-12-11 12:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa  # noqa: F401
from alembic import op

revision: str = "a4c6e8f0b246"
down_revision: str | Sequence[str] | None = "f3b5d7e9a135"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: table -> (HNSW index, dimensions)
COLUMNS = {
    "image_embeddings": ("ix_image_embeddings_embedding_hnsw", 1024),
    "image_clip_embeddings": ("ix_image_clip_embeddings_embedding_hnsw", 768),
}


def _convert(kind: str) -> None:
    for table, (index, dim) in COLUMNS.items():
        op.execute(f"DROP INDEX IF EXISTS {index}")
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN embedding TYPE {kind}({dim})"
            f" USING embedding::{kind}({dim})"
        )
        op.execute(
            f"CREATE INDEX {index} ON {table} USING hnsw (embedding {kind}_cosine_ops)"
            " WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "INSERT INTO vector_index_churn (table_name, changed, rebuilt_at)"
            f" VALUES ('{table}', 0, now()) ON CONFLICT (table_name)"
            " DO UPDATE SET changed = 0, rebuilt_at = now()"
        )


def upgrade() -> None:
    """Convert both embedding columns to ``halfvec`` and rebuild their HNSW indexes."""
    _convert("halfvec")


def downgrade() -> None:
    """Convert both embedding columns back to ``vector`` and rebuild their HNSW indexes."""
    _convert("vector")
