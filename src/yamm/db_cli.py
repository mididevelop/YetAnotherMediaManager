"""Database maintenance from the command line (``yamm-db``), per catalog or ``--all``.

* ``status``: sizes, dead rows and the last (auto)vacuum/analysis per table, indexes never
  used, the embeddings of removed images (due for pruning / within the grace period), the
  server's memory settings and the catalog's maintenance schedule; only reads
* ``analyze``: ``ANALYZE`` of every table
* ``vacuum``: ``VACUUM (ANALYZE)`` of every table
* ``prune``: delete the CNN embeddings of images removed more than ``--after-days``
  (``<Maintenance> PruneAfterDays``, 30) ago and finished jobs older than ``--jobs-days``
  (``<Jobs> KeepDays``, 30), and forgets removed files of that age that are gone for good
  (their folder holds them no more, or it was moved or deleted; a folder that is only
  unreachable keeps them); needs a backup younger than a day (one is written otherwise,
  ``--no-backup`` goes without), ``--dry-run`` only counts
* ``reindex``: rebuild the HNSW indexes whose vectors changed by ``<Maintenance>
  ReindexThreshold`` (20 %) since their last rebuild (``--force``: all of them) with
  ``REINDEX INDEX CONCURRENTLY``; online, ``--dry-run`` only shows the counts
* ``compact``: rewrite tables with ``VACUUM FULL`` (``--table``, default: those with at
  least a fifth of dead rows) to give the space back to the disk; it locks each table
  completely, so it refuses while a server uses the catalog, and needs a recent backup
  like ``prune``
* ``maintain``: what the server's schedule runs (prune the embeddings and removed files,
  vacuum, rebuild worn indexes), recorded as the catalog's last maintenance

All but ``compact`` work online while a server runs, one table after another.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm.backup import (
    BackupError,
    BackupSettings,
    create_backup,
    database_of,
    find_tools,
    list_backups,
)
from yamm.shared.catalogs import (
    CatalogError,
    CatalogManager,
    CatalogSettings,
    add_catalog_argument,
    catalog_database,
)
from yamm.shared.cli import friendly_errors
from yamm.shared.config import ConfigDict, config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import (
    DatabaseStatus,
    MaintenanceOptions,
    analyze_database,
    bloated_tables,
    compact,
    database_status,
    maintain,
    prunable_embeddings,
    prunable_removed_files,
    prunable_undo,
    prune_embeddings,
    prune_removed_files,
    prune_undo,
    statistics_lost,
    vacuum_tables,
)
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging, get_logger
from yamm.shared.vector_indexes import IndexChurn, index_churn, rebuild

log = get_logger(__name__)

COMMANDS = ("status", "analyze", "vacuum", "prune", "reindex", "compact", "maintain")
#: commands that delete or rewrite data: they need a recent backup
NEED_BACKUP = frozenset({"prune", "compact"})
#: ``prune`` and ``compact`` need a backup at most this old
BACKUP_MAX_AGE = timedelta(days=1)
DEFAULT_JOB_KEEP_DAYS = 30
_FINISHED = "status NOT IN ('queued', 'running') AND finished_at < :before"


def size(value: float) -> str:
    """Return ``value`` bytes as "12.3 MB" (powers of 1024)."""
    for unit in ("B", "kB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _when(value: datetime | None) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M") if value else "never"


def render_churn(churn: IndexChurn, threshold: float) -> str:
    """Return one line about an HNSW index and the vectors changed since its rebuild."""
    rebuilt = _when(churn.rebuilt_at) if churn.rebuilt_at else "not since the counting began"
    due = ", due for a rebuild" if threshold > 0 and churn.due(threshold) else ""
    return (
        f"{churn.index} ({size(churn.size)}): {churn.changed} of {churn.rows} vectors"
        f" changed ({churn.ratio:.0%}), rebuilt {rebuilt}{due}"
    )


def render_status(status: DatabaseStatus, after_days: int, threshold: float = 0.2) -> str:
    """Return the report of ``yamm-db status`` for one catalog."""
    lines = [f"{status.database}: {size(status.size)}"]
    if status.maintenance_days is not None:
        plan = f"every {status.maintenance_days} days" if status.maintenance_days else "by hand"
        lines.append(f"  maintenance: {plan}, last {_when(status.maintenance_at)}")
    lines.append(
        f"  {'table':<28} {'size':>10} {'indexes':>10} {'rows':>9} {'dead':>7}"
        f"  {'vacuum':<16}  {'analyze':<16}"
    )
    for t in status.tables:
        dead = f"{t.dead_rows}" if t.dead_rows else "-"
        lines.append(
            f"  {t.name:<28} {size(t.total_bytes):>10} {size(t.index_bytes):>10}"
            f" {t.live_rows:>9} {dead:>7}  {_when(t.last_vacuum):<16}  {_when(t.last_analyze):<16}"
        )
    since = f" since {_when(status.stats_reset)}" if status.stats_reset else ""
    if status.stats_lost:
        lines.append(
            "  note: the server lost its statistics (stopped without a clean shutdown):"
            " dead rows, last runs and index use are unknown; `yamm-db analyze` restores"
            " the planner's estimates"
        )
    elif status.unused_indexes:
        lines.append(f"  indexes not used{since}:")
        lines += [f"    {i.name} ({i.table}, {size(i.bytes)})" for i in status.unused_indexes]
    lines += [f"  {render_churn(c, threshold)}" for c in status.vector_indexes]
    lines += [
        f"  warning: invalid index {name} (an interrupted rebuild; `yamm-db reindex` drops it)"
        for name in status.invalid_indexes
    ]
    lines.append(
        f"  embeddings of removed images: {status.prunable_embeddings} due for pruning,"
        f" {status.waiting_embeddings} within the {after_days} days grace period"
    )
    settings = ", ".join(f"{s.name}={s.value}" for s in status.settings)
    lines.append(f"  server: {settings}")
    lines += [f"  warning: {s.name} {s.warning}" for s in status.settings if s.warning]
    return "\n".join(lines)


async def _count_jobs(engine: AsyncEngine, before: datetime) -> int:
    async with engine.connect() as conn:
        return int(
            await conn.scalar(
                text(f"SELECT count(*) FROM jobs WHERE {_FINISHED}"), {"before": before}
            )
            or 0
        )


async def _delete_jobs(engine: AsyncEngine, before: datetime) -> int:
    async with engine.begin() as conn:
        result = await conn.execute(text(f"DELETE FROM jobs WHERE {_FINISHED}"), {"before": before})
    return int(result.rowcount or 0)


def ensure_backup(db: DatabaseSettings, backups: BackupSettings, now: datetime) -> Path:
    """Return a backup of ``db`` younger than a day, writing one if there is none."""
    directory = backups.options().directory
    found = list_backups(directory, database_of(db))
    if found and now - found[0].created < BACKUP_MAX_AGE:
        return found[0].path
    return create_backup(find_tools(backups), db, directory).path


async def _reindex(
    engine: AsyncEngine, options: MaintenanceOptions, *, force: bool, dry_run: bool
) -> dict[str, Any]:
    churn = await index_churn(engine)
    due = [c for c in churn if force or c.due(options.reindex_threshold)]
    for c in churn:
        print(f"{engine.url.database}: {render_churn(c, options.reindex_threshold)}")
    if dry_run:
        return {"due": [c.table for c in due]}
    for c in due:
        print(f"{engine.url.database}: rebuilding {c.index} …")
        await rebuild(engine, c.table, memory=options.reindex_memory)
    return {"rebuilt": [c.table for c in due]}


async def _compact(engine: AsyncEngine, tables: list[str], *, dry_run: bool) -> dict[str, Any]:
    database = engine.url.database
    if not tables:
        tables = await bloated_tables(engine)
        if not tables and await statistics_lost(engine):
            print(f"{database}: statistics lost, name the tables with --table")
            return {"tables": []}
    if not tables:
        print(f"{database}: nothing to compact")
        return {"tables": []}
    if dry_run:
        print(f"{database}: would compact {', '.join(tables)}")
        return {"tables": tables}
    lock = InstanceLock(engine)
    await lock.acquire()  # no server on the catalog: VACUUM FULL locks out its queries
    try:
        freed = await compact(engine, tables)
    finally:
        await lock.release()
    print(f"{database}: compacted {', '.join(tables)}, {size(max(freed, 0))} given back")
    return {"tables": tables, "freed": freed}


async def run(
    command: str,
    db: DatabaseSettings,
    *,
    options: MaintenanceOptions,
    jobs_days: int,
    dry_run: bool = False,
    force: bool = False,
    tables: Sequence[str] = (),
) -> dict[str, Any]:
    """Run ``command`` on the catalog of ``db``; return what it found or did."""
    after_days = options.prune_after_days
    engine = create_engine(db)
    try:
        match command:
            case "status":
                status = await database_status(engine, after_days)
                print(render_status(status, after_days, options.reindex_threshold))
                return {"size": status.size}
            case "analyze":
                await analyze_database(engine)
                return {}
            case "vacuum":
                return {"tables": await vacuum_tables(engine)}
            case "prune":
                before = datetime.now(UTC) - timedelta(days=jobs_days)
                if dry_run:
                    due, waiting = await prunable_embeddings(engine, after_days)
                    files = await prunable_removed_files(engine, after_days)
                    jobs = await _count_jobs(engine, before) if jobs_days > 0 else 0
                    undo = await prunable_undo(engine)
                    print(
                        f"{database_of(db)}: would delete {due} embeddings of removed images"
                        f" ({waiting} within the grace period), forget {files} removed files"
                        f" that are gone, delete {jobs} finished jobs and {undo} undo entries"
                    )
                    return {
                        "embeddings": due,
                        "waiting": waiting,
                        "files": files,
                        "jobs": jobs,
                        "undo": undo,
                    }
                pruned = await prune_embeddings(engine, after_days)
                files = await prune_removed_files(engine, after_days)
                jobs = await _delete_jobs(engine, before) if jobs_days > 0 else 0
                undo = await prune_undo(engine)
                print(
                    f"{database_of(db)}: deleted {pruned} embeddings of removed images,"
                    f" forgot {files} removed files that are gone, deleted {jobs} finished jobs"
                    f" and {undo} undo entries"
                )
                return {"embeddings": pruned, "files": files, "jobs": jobs, "undo": undo}
            case "reindex":
                return await _reindex(engine, options, force=force, dry_run=dry_run)
            case "compact":
                return await _compact(engine, list(tables), dry_run=dry_run)
            case "maintain":
                result = await maintain(engine, options=options)
                rebuilt = f", rebuilt {', '.join(result.reindexed)}" if result.reindexed else ""
                print(
                    f"{database_of(db)}: {result.pruned_embeddings} embeddings pruned,"
                    f" {result.pruned_removed_files} removed files forgotten,"
                    f" {result.pruned_undo} undo entries dropped,"
                    f" {result.tables} tables vacuumed{rebuilt}, {size(result.size_before)}"
                    f" → {size(result.size_after)} in {result.seconds:.0f} s"
                )
                return {
                    "embeddings": result.pruned_embeddings,
                    "files": result.pruned_removed_files,
                    "undo": result.pruned_undo,
                    "tables": result.tables,
                    "reindexed": result.reindexed,
                }
            case _:
                raise ValueError(f"unknown command {command!r}")
    finally:
        await engine.dispose()


def _targets(config: ConfigDict, catalog: str | None, every: bool) -> list[DatabaseSettings]:
    if not every:
        return [catalog_database(config, catalog)]
    catalogs = CatalogSettings.from_config(config)
    listed = asyncio.run(CatalogManager(catalogs).list_catalogs())
    return [catalogs.settings_for(c.database) for c in listed]


def _jobs_days(config: ConfigDict) -> int:
    return int(config.get("Jobs", {}).get("KeepDays", DEFAULT_JOB_KEEP_DAYS))


@friendly_errors
def main(argv: Sequence[str] | None = None) -> None:
    """``yamm-db``: maintain the catalog databases (see the module docstring)."""
    parser = argparse.ArgumentParser(description="Maintain the YAMM catalog databases.")
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument("--all", action="store_true", help="every catalog")
    parser.add_argument(
        "--after-days",
        type=int,
        help="prune embeddings of images removed longer ago"
        " (default: <Maintenance> PruneAfterDays)",
    )
    parser.add_argument(
        "--jobs-days",
        type=int,
        help="prune finished jobs older than this, 0: none (default: <Jobs> KeepDays)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="prune, reindex, compact: only show what is due"
    )
    parser.add_argument(
        "--no-backup", action="store_true", help="prune, compact: go without a recent backup"
    )
    parser.add_argument("--force", action="store_true", help="reindex: every HNSW index")
    parser.add_argument(
        "--table", action="append", default=[], help="compact: this table (repeatable)"
    )
    args = parser.parse_args(argv)
    configure_logging("WARNING" if args.command == "status" else "INFO")
    config = load_config(args.config)
    options = MaintenanceOptions.from_config(config)
    if args.after_days is not None:
        options = replace(options, prune_after_days=max(args.after_days, 0))
    jobs_days = _jobs_days(config) if args.jobs_days is None else max(args.jobs_days, 0)
    try:
        targets = _targets(config, args.catalog, args.all)
    except CatalogError as exc:
        sys.exit(str(exc))
    backups = BackupSettings.from_config(config)
    for db in targets:
        if args.command in NEED_BACKUP and not (args.dry_run or args.no_backup):
            try:
                backup = ensure_backup(db, backups, datetime.now(UTC))
            except BackupError as exc:
                sys.exit(f"{database_of(db)}: no recent backup and none could be written: {exc}")
            print(f"{database_of(db)}: backup {backup}")
        try:
            asyncio.run(
                run(
                    args.command,
                    db,
                    options=options,
                    jobs_days=jobs_days,
                    dry_run=args.dry_run,
                    force=args.force,
                    tables=args.table,
                )
            )
        except InstanceLockedError as exc:
            sys.exit(f"{database_of(db)}: compact refused, stop the server first: {exc}")
        except ValueError as exc:
            sys.exit(f"{database_of(db)}: {exc}")
