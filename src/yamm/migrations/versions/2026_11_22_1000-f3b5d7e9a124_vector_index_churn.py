"""vector index churn: HNSW parameters written down, changes counted since a rebuild.

The two HNSW indexes get their parameters explicitly (``m = 16, ef_construction = 64``,
pgvector's defaults they were built with), so a rebuild is reproducible and a change a
deliberate one. Deleted or replaced vectors stay in an HNSW graph as dead entries until
the index is rebuilt; statement-level triggers count them per table in
``vector_index_churn`` (on disk, unlike the server's statistics), which the maintenance
reads to decide on ``REINDEX``.

Revision ID: f3b5d7e9a124
Revises: e2a4c6d8f913
Create Date: 2026-11-22 10:00:00.000000
"""

from collections.abc import Sequence

# Kept even if unused: the ruff post-write hook must not strip them.
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op

revision: str = "f3b5d7e9a124"
down_revision: str | Sequence[str] | None = "e2a4c6d8f913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = {
    "image_embeddings": "ix_image_embeddings_embedding_hnsw",
    "image_clip_embeddings": "ix_image_clip_embeddings_embedding_hnsw",
}
FUNCTION = "yamm_count_vector_churn"


def upgrade() -> None:
    """Set the HNSW parameters, create the counter table and its triggers."""
    for index in INDEXES.values():
        op.execute(f"ALTER INDEX {index} SET (m = 16, ef_construction = 64)")
    op.create_table(
        "vector_index_churn",
        sa.Column("table_name", sa.String(64), primary_key=True),
        sa.Column("changed", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("rebuilt_at", sa.DateTime(timezone=True), nullable=True),
    )
    # an upsert: yamm-reset empties the counter table but keeps the CNN embeddings
    op.execute(
        f"""
        CREATE FUNCTION {FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO vector_index_churn AS c (table_name, changed)
            SELECT TG_TABLE_NAME, count(*) FROM old_rows
            ON CONFLICT (table_name) DO UPDATE SET changed = c.changed + EXCLUDED.changed;
            RETURN NULL;
        END $$
        """
    )
    for table in INDEXES:
        for event in ("DELETE", "UPDATE"):
            op.execute(
                f"CREATE TRIGGER {table}_churn_{event.lower()} AFTER {event} ON {table}"
                f" REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT"
                f" EXECUTE FUNCTION {FUNCTION}()"
            )


def downgrade() -> None:
    """Drop the triggers, the counter table and the explicit HNSW parameters."""
    for table in INDEXES:
        for event in ("delete", "update"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_churn_{event} ON {table}")
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}()")
    op.drop_table("vector_index_churn")
    for index in INDEXES.values():
        op.execute(f"ALTER INDEX {index} RESET (m, ef_construction)")
