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
images removed from the catalog more than ``<Maintenance> PruneAfterDays`` ago and runs
``VACUUM (ANALYZE)`` on every table, one after another, so it can be cancelled between
two tables. Neither blocks reading or writing. The embeddings stay bound to the file
path, not to the catalog image: ``yamm-reset`` keeps them on purpose and a new catalog
can copy them, so a new import of the same files needs no new analysis; an image
removed by mistake and added again within the grace period keeps its embedding too.
Embeddings of files that were never in the catalog are never pruned. Then it forgets the
removed files of that age that are gone for good (``catalog_removed_files`` only keeps
the folder watch away from files that still exist; see :func:`gone_files`). Last, it
rebuilds the HNSW index of a vector table once a fifth of its vectors were deleted or replaced
since the last rebuild (:mod:`yamm.shared.vector_indexes`). The outcome is stored in the
catalog's ``catalog_info`` (it travels with backups).

:func:`compact` rewrites tables with ``VACUUM FULL`` after large deletions (gives the
space back to the disk); it locks each table completely while it runs, so ``yamm-db
compact`` refuses while a server uses the catalog.

:func:`database_status` reports what ``yamm-db status`` shows: sizes, dead rows, the
last (auto)vacuum and analysis per table, unused indexes, the embeddings waiting to be
pruned and the memory settings of the server.
"""

import asyncio
import json
import time
from bisect import bisect_left
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from yamm.shared.database import DatabaseSettings, affected_rows, create_engine
from yamm.shared.logging import get_logger
from yamm.shared.vector_indexes import (
    DEFAULT_REINDEX_THRESHOLD,
    VECTOR_INDEXES,
    IndexChurn,
    index_churn,
    rebuild,
    reset_churn,
)

log = get_logger(__name__)

#: tables with fewer changed rows since their last analysis are left to autovacuum
MIN_CHANGED_ROWS = 500
#: embeddings of removed images are kept this many days (re-adding them needs no analysis)
DEFAULT_PRUNE_AFTER_DAYS = 30
#: server settings shown by :func:`database_status`, with the least value advised
#: for a large catalog (bytes; ``None``: only shown)
SETTINGS: dict[str, int | None] = {
    "shared_buffers": 256 * 1024**2,
    "maintenance_work_mem": 256 * 1024**2,
    "effective_cache_size": None,
    "work_mem": None,
    "random_page_cost": None,
    "jit": None,
}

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


#: removed paths with the time of their latest removal (Darktable images and files)
_REMOVED = (
    "WITH removed AS ("
    " SELECT path, max(removed_at) AS at FROM ("
    "  SELECT path, removed_at FROM catalog_removed"
    "  UNION ALL SELECT path, removed_at FROM catalog_removed_files) r"
    " GROUP BY path)"
)
#: embeddings of removed images that are not in the catalog (again)
_ORPHAN = (
    " NOT EXISTS (SELECT 1 FROM catalog_images c"
    "  WHERE c.path = e.file_path OR c.original_path = e.file_path)"
)
_PRUNE_EMBEDDINGS = text(
    f"{_REMOVED} DELETE FROM image_embeddings e USING removed r"
    f" WHERE r.path = e.file_path AND r.at < :before AND{_ORPHAN}"
)
_PRUNABLE = text(
    f"{_REMOVED} SELECT count(*) FILTER (WHERE r.at < :before),"
    " count(*) FILTER (WHERE r.at >= :before)"
    f" FROM image_embeddings e JOIN removed r ON r.path = e.file_path WHERE{_ORPHAN}"
)
_TABLES = text(
    "SELECT relname FROM pg_stat_user_tables WHERE schemaname = 'public' ORDER BY relname"
)
_SIZE = text("SELECT pg_database_size(current_database())")
_SIZES = text(
    "SELECT datname, pg_database_size(datname) FROM pg_database WHERE datname = ANY(:names)"
)
_RECORD = text(
    "UPDATE catalog_info SET maintenance_at = :at,"
    " maintenance_result = CAST(:result AS jsonb) WHERE id = 1"
)
_TABLE_STATUS = text(
    "SELECT s.relname, pg_total_relation_size(s.relid), pg_indexes_size(s.relid),"
    " greatest(c.reltuples, 0)::bigint, s.n_dead_tup,"
    " greatest(s.last_vacuum, s.last_autovacuum), greatest(s.last_analyze, s.last_autoanalyze)"
    " FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid"
    " WHERE s.schemaname = 'public'"
    " ORDER BY pg_total_relation_size(s.relid) DESC, s.relname"
)
_UNUSED_INDEXES = text(
    "SELECT s.indexrelname, s.relname, pg_relation_size(s.indexrelid)"
    " FROM pg_stat_user_indexes s JOIN pg_index i ON i.indexrelid = s.indexrelid"
    " WHERE s.schemaname = 'public' AND s.idx_scan = 0"
    " AND NOT i.indisunique AND NOT i.indisprimary"
    " ORDER BY pg_relation_size(s.indexrelid) DESC, s.indexrelname"
)
#: tables ever (auto)vacuumed or analysed according to the counters: none after a crash,
#: although the planner's estimates (kept on disk) show that they were analysed once
_MAINTAINED = text(
    "SELECT count(*) FILTER (WHERE coalesce(last_vacuum, last_autovacuum,"
    " last_analyze, last_autoanalyze) IS NOT NULL)"
    " FROM pg_stat_user_tables WHERE schemaname = 'public'"
)
#: tables with an estimate of their rows: they were analysed once (kept on disk)
_ESTIMATED = text(
    "SELECT count(*) FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid"
    " WHERE s.schemaname = 'public' AND c.reltuples > 0"
)
_INVALID = text(
    "SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid"
    " JOIN pg_namespace n ON n.oid = i.relnamespace"
    " WHERE n.nspname = 'public' AND NOT x.indisvalid ORDER BY 1"
)
_STATS_RESET = text("SELECT stats_reset FROM pg_stat_database WHERE datname = current_database()")
_SETTING = text(
    "SELECT current_setting(:name), setting::text, unit FROM pg_settings WHERE name = :name"
)
_UNITS = {"8kB": 8 * 1024, "kB": 1024, "MB": 1024**2, "GB": 1024**3}


@dataclass(frozen=True, slots=True)
class MaintenanceOptions:
    """``<Maintenance>`` settings of a run: grace period, rebuild threshold and memory."""

    #: embeddings of images removed longer ago are pruned
    prune_after_days: int = DEFAULT_PRUNE_AFTER_DAYS
    #: share of changed vectors from which an HNSW index is rebuilt (0: never)
    reindex_threshold: float = DEFAULT_REINDEX_THRESHOLD
    #: ``maintenance_work_mem`` of a rebuild, e.g. ``"2GB"`` (``None``: the server's)
    reindex_memory: str | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Read ``PruneAfterDays``, ``ReindexThreshold`` and ``ReindexMemory``."""
        section: dict[str, Any] = config.get("Maintenance", {})
        memory = str(section.get("ReindexMemory") or "").strip() or None
        return cls(
            prune_after_days=max(int(section.get("PruneAfterDays", DEFAULT_PRUNE_AFTER_DAYS)), 0),
            reindex_threshold=max(
                float(section.get("ReindexThreshold", DEFAULT_REINDEX_THRESHOLD)), 0.0
            ),
            reindex_memory=memory,
        )


#: the options of a run when the config says nothing
DEFAULT_OPTIONS = MaintenanceOptions()


def _before(after_days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=max(after_days, 0))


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
    #: embeddings of removed images still within the grace period
    waiting_embeddings: int = 0
    #: vector tables whose HNSW index was rebuilt
    reindexed: list[str] = field(default_factory=list)
    #: entries of removed files that are gone for good, forgotten
    pruned_removed_files: int = 0
    #: entries of the undo history older than :data:`UNDO_KEEP_DAYS`, dropped
    pruned_undo: int = 0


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


async def prunable_embeddings(
    engine: AsyncEngine, after_days: int = DEFAULT_PRUNE_AFTER_DAYS
) -> tuple[int, int]:
    """Count the removed images' embeddings: due for pruning, and still waiting."""
    async with engine.connect() as conn:
        due, waiting = (await conn.execute(_PRUNABLE, {"before": _before(after_days)})).one()
    return int(due), int(waiting)


async def prune_embeddings(engine: AsyncEngine, after_days: int = DEFAULT_PRUNE_AFTER_DAYS) -> int:
    """Delete the embeddings of images removed more than ``after_days`` ago."""
    async with engine.begin() as conn:
        pruned = (await conn.execute(_PRUNE_EMBEDDINGS, {"before": _before(after_days)})).rowcount
    log.info("%s: deleted %d embeddings of removed images", engine.url.database, pruned)
    return pruned


_REMOVED_FILES = text("SELECT path FROM catalog_removed_files WHERE removed_at < :before")
#: folders the catalog still knows: those of its images (and their originals) and the
#: watched ones; a missing folder above one of them is unreachable, not gone
_KNOWN_FOLDERS = text(
    "SELECT folder FROM catalog_images UNION SELECT path FROM catalog_watch_folders"
)
_KNOWN_ORIGINALS = text(
    "SELECT DISTINCT original_path FROM catalog_images WHERE original_path IS NOT NULL"
)
_DROP_REMOVED_FILES = text("DELETE FROM catalog_removed_files WHERE path = ANY(:paths)")


def gone_files(paths: list[str], known_folders: list[str]) -> list[str]:
    """Return the ``paths`` whose file is gone for good (blocking, reads the file system).

    A path counts as gone when its folder exists but the file does not, or when its
    folder is missing and no folder in ``known_folders`` (catalog images, watched
    folders) lies in the topmost missing folder: that folder was moved or deleted. A
    missing folder above known ones is unreachable instead (a drive not connected, a
    folder not mounted into the container), and its files may come back.
    """
    known = sorted(known_folders)
    is_dir: dict[Path, bool] = {}

    def exists(folder: Path) -> bool:
        if folder not in is_dir:
            is_dir[folder] = folder.is_dir()
        return is_dir[folder]

    def holds_known(folder: Path) -> bool:
        name = str(folder)
        prefix = name.rstrip("/") + "/"
        index = bisect_left(known, prefix)  # the first folder below it, if any
        below = index < len(known) and known[index].startswith(prefix)
        return below or name in known_set

    known_set = set(known)

    gone: list[str] = []
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            continue
        if exists(path.parent):
            if not path.exists(follow_symlinks=False):
                gone.append(raw)
            continue
        top = path.parent
        for parent in path.parent.parents:
            if exists(parent):
                break
            top = parent
        if not holds_known(top):
            gone.append(raw)
    return gone


async def _gone_removed_files(engine: AsyncEngine, after_days: int) -> list[str]:
    async with engine.connect() as conn:
        due = {"before": _before(after_days)}
        paths = list((await conn.execute(_REMOVED_FILES, due)).scalars())
        if not paths:
            return []
        folders = list((await conn.execute(_KNOWN_FOLDERS)).scalars())
        originals = (await conn.execute(_KNOWN_ORIGINALS)).scalars()
    folders += [str(Path(original).parent) for original in originals]
    return await asyncio.to_thread(gone_files, paths, folders)


async def prunable_removed_files(
    engine: AsyncEngine, after_days: int = DEFAULT_PRUNE_AFTER_DAYS
) -> int:
    """Count the removed files that are gone and were removed more than ``after_days`` ago."""
    return len(await _gone_removed_files(engine, after_days))


async def prune_removed_files(
    engine: AsyncEngine, after_days: int = DEFAULT_PRUNE_AFTER_DAYS
) -> int:
    """Forget removed files that are gone for good (see :func:`gone_files`).

    ``catalog_removed_files`` keeps the folder watch from adding a removed file again;
    for a file that no longer exists the entry is of no use. Only entries older than
    ``after_days`` go: until then they still lead :func:`prune_embeddings` to the
    embeddings of their files, so run that first.
    """
    gone = await _gone_removed_files(engine, after_days)
    if gone:
        async with engine.begin() as conn:
            await conn.execute(_DROP_REMOVED_FILES, {"paths": gone})
    log.info("%s: forgot %d removed files that are gone", engine.url.database, len(gone))
    return len(gone)


#: changes older than this many days can no longer be taken back (``catalog_undo``)
UNDO_KEEP_DAYS = 30
_EXPIRED_UNDO = "FROM catalog_undo WHERE created_at < now() - make_interval(days => :days)"
_PRUNE_UNDO = text(f"DELETE {_EXPIRED_UNDO}")
_COUNT_UNDO = text(f"SELECT count(*) {_EXPIRED_UNDO}")


async def prunable_undo(engine: AsyncEngine, keep_days: int = UNDO_KEEP_DAYS) -> int:
    """Count the undo history's entries older than ``keep_days``."""
    async with engine.connect() as conn:
        return (await conn.execute(_COUNT_UNDO, {"days": keep_days})).scalar_one()


async def prune_undo(engine: AsyncEngine, keep_days: int = UNDO_KEEP_DAYS) -> int:
    """Drop the undo history's entries older than ``keep_days``; return how many."""
    async with engine.begin() as conn:
        return affected_rows(await conn.execute(_PRUNE_UNDO, {"days": keep_days}))


async def _vacuum(engine: AsyncEngine, table: str) -> None:
    # VACUUM cannot run inside a transaction
    async with engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        quoted = conn.dialect.identifier_preparer.quote(table)
        await conn.execute(text(f"VACUUM (ANALYZE) {quoted}"))


async def vacuum_tables(
    engine: AsyncEngine,
    progress: MaintenanceProgress | None = None,
    check: Callable[[], None] = lambda: None,
) -> int:
    """Vacuum and analyse every table, one after another; return their number."""
    progress = progress or MaintenanceProgress()
    async with engine.connect() as conn:
        tables = list((await conn.execute(_TABLES)).scalars())
    progress.phase, progress.total, progress.done = "vacuum", len(tables), 0
    for table in tables:
        check()
        progress.current = table
        await _vacuum(engine, table)
        progress.done += 1
    progress.current = None
    log.info("%s: vacuumed and analysed %d tables", engine.url.database, len(tables))
    return len(tables)


async def database_size(engine: AsyncEngine) -> int:
    """Return the size of the database (bytes)."""
    async with engine.connect() as conn:
        return int(await conn.scalar(_SIZE) or 0)


async def maintain(
    engine: AsyncEngine,
    progress: MaintenanceProgress | None = None,
    check: Callable[[], None] = lambda: None,
    *,
    options: MaintenanceOptions = DEFAULT_OPTIONS,
) -> MaintenanceResult:
    """Prune removed images' embeddings, vacuum every table, rebuild worn HNSW indexes.

    ``check`` is called between the steps (raises to cancel); the outcome is recorded
    in ``catalog_info``.
    """
    progress = progress or MaintenanceProgress()
    started = time.monotonic()
    size_before = await database_size(engine)
    pruned = await prune_embeddings(engine, options.prune_after_days)
    _, waiting = await prunable_embeddings(engine, options.prune_after_days)
    forgotten = await prune_removed_files(engine, options.prune_after_days)
    pruned_undo = await prune_undo(engine)
    tables = await vacuum_tables(engine, progress, check)
    reindexed: list[str] = []
    if options.reindex_threshold > 0:
        due = [c for c in await index_churn(engine) if c.due(options.reindex_threshold)]
        if due:
            progress.phase, progress.total, progress.done = "reindex", len(due), 0
        for churn in due:
            check()
            progress.current = churn.index
            await rebuild(engine, churn.table, memory=options.reindex_memory)
            reindexed.append(churn.table)
            progress.done += 1
        progress.current = None
    progress.phase = "done"
    result = MaintenanceResult(
        pruned,
        tables,
        size_before,
        await database_size(engine),
        round(time.monotonic() - started, 1),
        waiting,
        reindexed,
        forgotten,
        pruned_undo,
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
    *,
    options: MaintenanceOptions = DEFAULT_OPTIONS,
) -> dict[str, Any]:
    """Run :func:`maintain` on the database of ``db`` with an engine of its own."""
    engine = create_engine(db)
    try:
        return asdict(await maintain(engine, progress, check, options=options))
    finally:
        await engine.dispose()


_BLOATED = text(
    "SELECT relname FROM pg_stat_user_tables WHERE schemaname = 'public'"
    " AND n_dead_tup >= :min_dead AND n_dead_tup >= :share * (n_live_tup + n_dead_tup)"
    " ORDER BY n_dead_tup DESC"
)


async def bloated_tables(
    engine: AsyncEngine, *, share: float = 0.2, min_dead: int = 1000
) -> list[str]:
    """Return the tables with at least ``share`` dead rows by the server's counters."""
    async with engine.connect() as conn:
        rows = await conn.execute(_BLOATED, {"share": share, "min_dead": min_dead})
        return list(rows.scalars())


async def compact(engine: AsyncEngine, tables: list[str]) -> int:
    """Rewrite ``tables`` with ``VACUUM (FULL, ANALYZE)``; return the bytes given back.

    Each table is locked completely while it is rewritten (no reads, no writes): only
    with no server on the catalog. A vector table's HNSW index is rebuilt with it.
    """
    before = await database_size(engine)
    async with engine.connect() as conn:
        present = set((await conn.execute(_TABLES)).scalars())
    for table in tables:
        if table not in present:
            raise ValueError(f"no table {table!r}")
    for table in tables:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            quoted = conn.dialect.identifier_preparer.quote(table)
            await conn.execute(text(f"VACUUM (FULL, ANALYZE) {quoted}"))
        if table in VECTOR_INDEXES:
            await reset_churn(engine, table)
        log.info("%s: compacted %s", engine.url.database, table)
    return before - await database_size(engine)


# --- status ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TableStatus:
    """Size and upkeep of one table."""

    name: str
    #: table, indexes and TOAST (bytes)
    total_bytes: int
    index_bytes: int
    #: the planner's estimate (kept on disk, survives a crash; 0: never analysed)
    live_rows: int
    dead_rows: int
    #: latest of the manual and the automatic run (``None``: never, or statistics lost)
    last_vacuum: datetime | None
    last_analyze: datetime | None


@dataclass(frozen=True, slots=True)
class IndexStatus:
    """An index never used since the statistics were reset (a candidate to drop)."""

    name: str
    table: str
    bytes: int


@dataclass(frozen=True, slots=True)
class Setting:
    """A server setting, its value as PostgreSQL shows it and a hint if it is low."""

    name: str
    value: str
    warning: str | None = None


@dataclass(frozen=True, slots=True)
class DatabaseStatus:
    """What ``yamm-db status`` shows for one catalog (read-only)."""

    database: str
    size: int
    tables: list[TableStatus]
    unused_indexes: list[IndexStatus]
    #: removed images' embeddings: due for pruning, still within the grace period
    prunable_embeddings: int
    waiting_embeddings: int
    settings: list[Setting]
    #: since when the server counts (index use, dead rows); ``None``: unknown
    stats_reset: datetime | None
    #: the catalog's schedule and last run (``None``: not migrated yet)
    maintenance_days: int | None = None
    maintenance_at: datetime | None = None
    #: the server lost its counters (stopped uncleanly): dead rows, last runs and index
    #: use mean nothing until autovacuum or ``ANALYZE`` has run
    stats_lost: bool = False
    #: the HNSW indexes with the vectors changed since their rebuild
    vector_indexes: list[IndexChurn] = field(default_factory=list)
    #: invalid indexes (an interrupted ``REINDEX CONCURRENTLY``)
    invalid_indexes: list[str] = field(default_factory=list)


def _bytes(setting: str, unit: str | None) -> int | None:
    if unit not in _UNITS:
        return None
    try:
        return int(setting) * _UNITS[unit]
    except ValueError:
        return None


async def _settings(conn: Any) -> list[Setting]:
    found: list[Setting] = []
    for name, least in SETTINGS.items():
        row = (await conn.execute(_SETTING, {"name": name})).first()
        if row is None:
            continue
        shown, raw, unit = row
        warning = None
        value = _bytes(raw, unit)
        if least is not None and value is not None and value < least:
            warning = f"below {least // 1024**2} MB: slow index builds / cache misses"
        found.append(Setting(name, shown, warning))
    return found


async def _schedule(conn: Any) -> tuple[int | None, datetime | None]:
    try:
        row = (
            await conn.execute(
                text("SELECT maintenance_days, maintenance_at FROM catalog_info WHERE id = 1")
            )
        ).first()
    except DBAPIError:
        await conn.rollback()
        return None, None
    return (row[0], row[1]) if row else (None, None)


async def _statistics_lost(conn: Any) -> bool:
    maintained = int(await conn.scalar(_MAINTAINED) or 0)
    return maintained == 0 and int(await conn.scalar(_ESTIMATED) or 0) > 0


async def statistics_lost(engine: AsyncEngine) -> bool:
    """Whether the server forgot this database's counters (stopped without a clean shutdown).

    The counters (dead rows, changed rows, last runs) live in memory and are written to
    disk only on a clean shutdown; after a crash they start from zero, so autovacuum
    waits until thousands of rows changed again. Tables the planner has estimates for
    (kept on disk, set by an analysis) but no run on record tell that they were lost.
    """
    async with engine.connect() as conn:
        return await _statistics_lost(conn)


async def restore_statistics(db: DatabaseSettings) -> bool:
    """Analyse the database of ``db`` if its counters were lost; return whether it did."""
    engine = create_engine(db)
    try:
        if not await statistics_lost(engine):
            return False
        log.warning(
            "%s: the server lost its statistics (no clean shutdown); analysing",
            engine.url.database,
        )
        await analyze_database(engine)
        return True
    finally:
        await engine.dispose()


async def table_sizes(conn: AsyncConnection | AsyncSession) -> list[TableStatus]:
    """Return the tables of the database behind ``conn``, the largest first."""
    return [TableStatus(*row) for row in (await conn.execute(_TABLE_STATUS)).all()]


async def database_sizes(
    conn: AsyncConnection | AsyncSession, databases: Sequence[str]
) -> dict[str, int]:
    """Return the size (bytes) of each of ``databases`` on the server of ``conn``.

    Databases that do not exist are left out.
    """
    rows = await conn.execute(_SIZES, {"names": list(databases)})
    return {name: int(size) for name, size in rows.all()}


async def database_status(
    engine: AsyncEngine, prune_after_days: int = DEFAULT_PRUNE_AFTER_DAYS
) -> DatabaseStatus:
    """Collect the status of the database behind ``engine`` (read-only)."""
    due, waiting = await prunable_embeddings(engine, prune_after_days)
    async with engine.connect() as conn:
        size = int(await conn.scalar(_SIZE) or 0)
        tables = await table_sizes(conn)
        unused = [IndexStatus(*row) for row in (await conn.execute(_UNUSED_INDEXES)).all()]
        stats_reset = await conn.scalar(_STATS_RESET)
        lost = await _statistics_lost(conn)
        invalid = list((await conn.execute(_INVALID)).scalars())
        settings = await _settings(conn)
        days, at = await _schedule(conn)
    return DatabaseStatus(
        engine.url.database or "",
        size,
        tables,
        unused,
        due,
        waiting,
        settings,
        stats_reset,
        days,
        at,
        stats_lost=lost,
        vector_indexes=await index_churn(engine),
        invalid_indexes=invalid,
    )
