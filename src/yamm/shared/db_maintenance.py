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

Scheduled maintenance (:func:`maintain`, per catalog: every ``maintenance_days`` from
``maintenance_hour`` on, see :func:`next_maintenance`) deletes the CNN embeddings of
images removed from the catalog and runs ``VACUUM (ANALYZE)`` on every table, one after
another, so it can be cancelled between two tables. Neither blocks reading or writing.
Embeddings of files that were never in the catalog stay: ``yamm-reset`` keeps them on
purpose, a new import of the same files then needs no new analysis. The outcome is
stored in the catalog's ``catalog_info`` (it travels with backups).
"""

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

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


#: embeddings of images removed from the catalog (never those of other files, see above)
_PRUNE_EMBEDDINGS = text(
    "DELETE FROM image_embeddings e"
    " WHERE NOT EXISTS (SELECT 1 FROM catalog_images c"
    "                   WHERE c.path = e.file_path OR c.original_path = e.file_path)"
    " AND (EXISTS (SELECT 1 FROM catalog_removed r WHERE r.path = e.file_path)"
    "      OR EXISTS (SELECT 1 FROM catalog_removed_files r WHERE r.path = e.file_path))"
)
_TABLES = text(
    "SELECT relname FROM pg_stat_user_tables WHERE schemaname = 'public' ORDER BY relname"
)
_SIZE = text("SELECT pg_database_size(current_database())")
_RECORD = text(
    "UPDATE catalog_info SET maintenance_at = :at,"
    " maintenance_result = CAST(:result AS jsonb) WHERE id = 1"
)


@dataclass(frozen=True, slots=True)
class MaintenanceResult:
    """What a maintenance run did."""

    #: CNN embeddings of removed images deleted
    pruned_embeddings: int
    #: tables vacuumed and analysed
    tables: int
    #: database size before and after (bytes)
    size_before: int
    size_after: int
    seconds: float


@dataclass(slots=True)
class MaintenanceProgress:
    """Live state of a maintenance run (the job overview reads it)."""

    phase: str = "prune"
    done: int = 0
    total: int = 0
    current: str | None = None


def next_maintenance(last: datetime | None, days: int, hour: int, now: datetime) -> datetime | None:
    """Return when the next scheduled run is due (``None``: no schedule).

    ``now`` is aware; ``hour`` is read in its time zone. A catalog never maintained is
    due today from ``hour`` on, else ``days`` after the day of its last run from ``hour``
    on (a server that was off then catches up when it runs again).
    """
    if days <= 0:
        return None
    if last is None:
        return now.replace(hour=hour, minute=0, second=0, microsecond=0)
    day = last.astimezone(now.tzinfo) + timedelta(days=days)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


def maintenance_due(last: datetime | None, days: int, hour: int, now: datetime) -> bool:
    """Whether the schedule asks for a run at ``now``."""
    due = next_maintenance(last, days, hour, now)
    return due is not None and now >= due


async def _vacuum(engine: AsyncEngine, table: str) -> None:
    # VACUUM cannot run inside a transaction
    async with engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        quoted = conn.dialect.identifier_preparer.quote(table)
        await conn.execute(text(f"VACUUM (ANALYZE) {quoted}"))


async def maintain(
    engine: AsyncEngine,
    progress: MaintenanceProgress | None = None,
    check: Callable[[], None] = lambda: None,
) -> MaintenanceResult:
    """Prune removed images' embeddings, then vacuum and analyse every table.

    ``check`` is called between the steps (raises to cancel); the outcome is recorded
    in ``catalog_info``.
    """
    progress = progress or MaintenanceProgress()
    started = time.monotonic()
    async with engine.begin() as conn:
        size_before = int(await conn.scalar(_SIZE) or 0)
        pruned = (await conn.execute(_PRUNE_EMBEDDINGS)).rowcount
        tables = list((await conn.execute(_TABLES)).scalars())
    log.info("%s: deleted %d embeddings of removed images", engine.url.database, pruned)
    progress.phase, progress.total = "vacuum", len(tables)
    for table in tables:
        check()
        progress.current = table
        await _vacuum(engine, table)
        progress.done += 1
    progress.phase, progress.current = "done", None
    async with engine.connect() as conn:
        size_after = int(await conn.scalar(_SIZE) or 0)
    result = MaintenanceResult(
        pruned, len(tables), size_before, size_after, round(time.monotonic() - started, 1)
    )
    await record_maintenance(engine, result)
    log.info("%s maintained: %s", engine.url.database, result)
    return result


async def record_maintenance(engine: AsyncEngine, result: MaintenanceResult) -> None:
    """Store the end and outcome of a run in ``catalog_info``."""
    async with engine.begin() as conn:
        await conn.execute(_RECORD, {"at": datetime.now(UTC), "result": json.dumps(asdict(result))})


async def maintain_catalog(
    db: DatabaseSettings,
    progress: MaintenanceProgress | None = None,
    check: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """Run :func:`maintain` on the database of ``db`` with an engine of its own."""
    engine = create_engine(db)
    try:
        return asdict(await maintain(engine, progress, check))
    finally:
        await engine.dispose()
