"""How far the HNSW index scans of a transaction search (pgvector).

An HNSW scan follows the ``hnsw.ef_search`` best candidates through the graph and returns
at most that many rows. pgvector's default of 40 misses some of the true nearest vectors:
compared with exact search on a large catalog (108 000 CNN vectors, 400
queries for the 20 nearest) it found 92.7 %, 100 found 96.4 %, 200 97.9 % (about 4 ms a
query) and 400 98.5 % (7 ms). :data:`DEFAULT_EF_SEARCH` searches that deep; a scan for
more rows searches deeper still.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: candidates followed through the graph at least (pgvector's default: 40)
DEFAULT_EF_SEARCH = 200
#: and at most (pgvector's limit)
MAX_EF_SEARCH = 1000
#: rows an iterative index scan may visit (pgvector's default of 20 000 would end deep
#: pages of a big catalog early)
MAX_SCAN_TUPLES = 1_000_000


def ef_search_for(rows: int) -> int:
    """Return the ``hnsw.ef_search`` for a scan that should return ``rows`` rows."""
    return min(max(rows, DEFAULT_EF_SEARCH), MAX_EF_SEARCH)


async def prepare_scan(session: AsyncSession, rows: int) -> None:
    """Let the index scans of this transaction return the ``rows`` nearest vectors.

    An HNSW scan returns at most ``ef_search`` rows, fewer when a filter drops some;
    iterative scans go on until enough rows passed the filter (pgvector >= 0.8).
    """
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search_for(rows)}"))
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    await session.execute(text(f"SET LOCAL hnsw.max_scan_tuples = {MAX_SCAN_TUPLES}"))
