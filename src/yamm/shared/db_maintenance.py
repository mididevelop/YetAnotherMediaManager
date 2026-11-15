"""Keep the planner's statistics current after mass changes (``ANALYZE``).

PostgreSQL's autovacuum analyses a table only after a share of its rows changed (YAMM's
large tables: 2 %, see the migration ``autovacuum_thresholds``), and a server that is
not shut down cleanly forgets the counters it decides by. Queries on a table that just
received thousands of rows (an import, an analysis, a restore) would be planned with the
old estimates until then. YAMM therefore analyses right away what a background job or a
command changed: the tables whose ``n_mod_since_analyze`` reached
:data:`MIN_CHANGED_ROWS`, or the whole database after a restore or a reset.

``ANALYZE`` reads a sample of each table and only blocks schema changes, never reads or
writes. The counters of the last second of changes may reach the statistics up to a few
seconds late; autovacuum covers those.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: tables with fewer changed rows since their last analysis are left to autovacuum
MIN_CHANGED_ROWS = 500

_CHANGED = text(
    "SELECT relname FROM pg_stat_user_tables"
    " WHERE schemaname = 'public' AND n_mod_since_analyze >= :min_rows"
    " ORDER BY relname"
)


async def analyze_changed(engine: AsyncEngine, *, min_rows: int = MIN_CHANGED_ROWS) -> list[str]:
    """Analyse the tables with at least ``min_rows`` changed rows; return their names."""
    async with engine.connect() as conn:
        tables = list((await conn.execute(_CHANGED, {"min_rows": min_rows})).scalars())
        if tables:
            quote = conn.dialect.identifier_preparer.quote
            await conn.execute(text("ANALYZE " + ", ".join(quote(t) for t in tables)))
            await conn.commit()
    if tables:
        log.info("analysed %s", ", ".join(tables))
    return tables


async def analyze_database(engine: AsyncEngine) -> None:
    """Analyse every table of the database (after a restore or a reset)."""
    async with engine.connect() as conn:
        await conn.execute(text("ANALYZE"))
        await conn.commit()
    log.info("analysed database %s", engine.url.database)


async def analyze_catalog(db: DatabaseSettings, *, everything: bool = True) -> list[str]:
    """Analyse the database of ``db`` (or only its changed tables) with an engine of its own.

    Return the tables analysed (``["*"]`` for the whole database).
    """
    engine = create_engine(db)
    try:
        if everything:
            await analyze_database(engine)
            return ["*"]
        return await analyze_changed(engine)
    finally:
        await engine.dispose()
