"""The HNSW indexes of the embeddings: how much changed since their rebuild, rebuilding.

An HNSW graph keeps deleted or replaced vectors as dead entries until it is rebuilt;
with many of them searches walk through more of the graph and find a little less. The
migration ``vector_index_churn`` counts, per table, the vectors deleted or updated
since the last rebuild (statement-level triggers into ``vector_index_churn``, on disk,
so the count survives a crash unlike the server's statistics). The maintenance rebuilds
an index once that count reaches ``<Maintenance> ReindexThreshold`` (20 %) of the table's
rows.

:func:`rebuild` runs ``REINDEX INDEX CONCURRENTLY``: searches and writes go on, the old
index serves until the new one is ready. It can take minutes for a large catalog and
needs ``maintenance_work_mem`` for the graph (a parallel build also as much room in
``/dev/shm``); ``<Maintenance> ReindexMemory`` raises it for the session. A failed or
interrupted rebuild leaves an invalid copy (``…_ccnew``), which is dropped.
"""

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, String, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: the vector tables and their HNSW index
VECTOR_INDEXES = {
    "image_embeddings": "ix_image_embeddings_embedding_hnsw",
    "image_clip_embeddings": "ix_image_clip_embeddings_embedding_hnsw",
}
#: share of a table's vectors changed since the rebuild from which it is rebuilt
DEFAULT_REINDEX_THRESHOLD = 0.2
#: smaller tables are never rebuilt by the threshold (their graph is cheap to search)
MIN_REINDEX_ROWS = 1000


class VectorIndexChurn(Base):
    """Vectors of a table deleted or replaced since its HNSW index was rebuilt."""

    __tablename__ = "vector_index_churn"

    table_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    changed: Mapped[int] = mapped_column(BigInteger, server_default="0")
    rebuilt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@dataclass(frozen=True, slots=True)
class IndexChurn:
    """An HNSW index, its table's rows and the vectors changed since its rebuild."""

    table: str
    index: str
    #: the planner's estimate (0: never analysed)
    rows: int
    changed: int
    #: ``None``: not rebuilt since the counting started
    rebuilt_at: datetime | None
    size: int

    @property
    def ratio(self) -> float:
        """Return the changed vectors as a share of the rows."""
        return self.changed / self.rows if self.rows else 0.0

    def due(self, threshold: float = DEFAULT_REINDEX_THRESHOLD) -> bool:
        """Whether the index should be rebuilt."""
        return self.rows >= MIN_REINDEX_ROWS and self.ratio >= threshold


_CHURN = text(
    "SELECT c.relname, greatest(c.reltuples, 0)::bigint, pg_relation_size(i.oid),"
    " coalesce(v.changed, 0), v.rebuilt_at"
    " FROM pg_class c JOIN pg_class i ON i.relname = :index"
    " LEFT JOIN vector_index_churn v ON v.table_name = c.relname"
    " WHERE c.relname = :table AND c.relkind = 'r'"
)
_RESET = text(
    "INSERT INTO vector_index_churn (table_name, changed, rebuilt_at) VALUES (:t, 0, :at)"
    " ON CONFLICT (table_name) DO UPDATE SET changed = 0, rebuilt_at = EXCLUDED.rebuilt_at"
)
_LEFTOVERS = text(
    "SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid"
    " WHERE NOT x.indisvalid AND i.relname LIKE :pattern"
)


async def index_churn(engine: AsyncEngine) -> list[IndexChurn]:
    """Return the HNSW indexes that exist, with the vectors changed since their rebuild."""
    found: list[IndexChurn] = []
    async with engine.connect() as conn:
        for table, index in VECTOR_INDEXES.items():
            row = (await conn.execute(_CHURN, {"table": table, "index": index})).first()
            if row is not None:
                name, rows, size, changed, rebuilt_at = row
                found.append(IndexChurn(name, index, rows, changed, rebuilt_at, size))
    return found


async def _drop_leftovers(conn: AsyncConnection, index: str) -> list[str]:
    """Drop invalid copies an interrupted ``REINDEX CONCURRENTLY`` left behind."""
    pattern = index.replace("_", r"\_") + r"\_ccnew%"
    names = list((await conn.execute(_LEFTOVERS, {"pattern": pattern})).scalars())
    quote = conn.dialect.identifier_preparer.quote
    for name in names:
        await conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {quote(name)}"))
        log.warning("dropped %s, left behind by an interrupted rebuild", name)
    return names


async def reset_churn(engine: AsyncEngine, table: str) -> None:
    """Record that the index of ``table`` was just rebuilt (e.g. by ``VACUUM FULL``)."""
    async with engine.begin() as conn:
        await conn.execute(_RESET, {"t": table, "at": datetime.now(UTC)})


async def rebuild(engine: AsyncEngine, table: str, *, memory: str | None = None) -> None:
    """Rebuild the HNSW index of ``table`` online and reset its counter.

    ``memory`` (e.g. ``"2GB"``) is the session's ``maintenance_work_mem``; ``None``
    keeps the server's.
    """
    index = VECTOR_INDEXES[table]
    async with engine.connect() as conn:
        # REINDEX CONCURRENTLY cannot run inside a transaction
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        quote = conn.dialect.identifier_preparer.quote
        await _drop_leftovers(conn, index)
        if memory:
            await conn.execute(
                text("SELECT set_config('maintenance_work_mem', :m, false)"), {"m": memory}
            )
        try:
            await conn.execute(text(f"REINDEX INDEX CONCURRENTLY {quote(index)}"))
        except BaseException:
            # the connection may be gone (cancelled); the next rebuild drops it then
            with contextlib.suppress(Exception):
                await _drop_leftovers(conn, index)
            raise
        await conn.execute(_RESET, {"t": table, "at": datetime.now(UTC)})
    log.info("%s: rebuilt %s", engine.url.database, index)


async def rebuild_due(
    engine: AsyncEngine,
    threshold: float = DEFAULT_REINDEX_THRESHOLD,
    *,
    memory: str | None = None,
) -> list[str]:
    """Rebuild every index that is due; return their tables."""
    done: list[str] = []
    for churn in await index_churn(engine):
        if churn.due(threshold):
            await rebuild(engine, churn.table, memory=memory)
            done.append(churn.table)
    return done
