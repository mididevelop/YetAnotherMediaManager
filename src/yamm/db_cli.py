"""Database maintenance from the command line (``yamm-db``), per catalog or ``--all``.

* ``status``: sizes, dead rows and the last (auto)vacuum/analysis per table, indexes never
  used, the embeddings of removed images (due for pruning / within the grace period), the
  server's memory settings and the catalog's maintenance schedule; only reads
* ``analyze``: ``ANALYZE`` of every table
* ``vacuum``: ``VACUUM (ANALYZE)`` of every table
* ``prune``: delete the CNN embeddings of images removed more than ``--after-days``
  (``<Maintenance> PruneAfterDays``, 30) ago and finished jobs older than ``--jobs-days``
  (``<Jobs> KeepDays``, 30); needs a backup younger than a day (one is written otherwise,
  ``--no-backup`` goes without), ``--dry-run`` only counts
* ``maintain``: what the server's schedule runs (prune the embeddings, vacuum), recorded
  as the catalog's last maintenance

None of them blocks a running server: all work online, one table after another.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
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
    analyze_database,
    database_status,
    maintain,
    prunable_embeddings,
    prune_after_days,
    prune_embeddings,
    vacuum_tables,
)
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

COMMANDS = ("status", "analyze", "vacuum", "prune", "maintain")
#: ``prune`` needs a backup at most this old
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


def render_status(status: DatabaseStatus, after_days: int) -> str:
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


async def run(
    command: str,
    db: DatabaseSettings,
    *,
    after_days: int,
    jobs_days: int,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run ``command`` on the catalog of ``db``; return what it found or did."""
    engine = create_engine(db)
    try:
        match command:
            case "status":
                status = await database_status(engine, after_days)
                print(render_status(status, after_days))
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
                    jobs = await _count_jobs(engine, before) if jobs_days > 0 else 0
                    print(
                        f"{database_of(db)}: would delete {due} embeddings of removed images"
                        f" ({waiting} within the grace period) and {jobs} finished jobs"
                    )
                    return {"embeddings": due, "waiting": waiting, "jobs": jobs}
                pruned = await prune_embeddings(engine, after_days)
                jobs = await _delete_jobs(engine, before) if jobs_days > 0 else 0
                print(
                    f"{database_of(db)}: deleted {pruned} embeddings of removed images"
                    f" and {jobs} finished jobs"
                )
                return {"embeddings": pruned, "jobs": jobs}
            case "maintain":
                result = await maintain(engine, prune_after_days=after_days)
                print(
                    f"{database_of(db)}: {result.pruned_embeddings} embeddings pruned,"
                    f" {result.tables} tables vacuumed, {size(result.size_before)}"
                    f" → {size(result.size_after)} in {result.seconds:.0f} s"
                )
                return {"embeddings": result.pruned_embeddings, "tables": result.tables}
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
    parser.add_argument("--dry-run", action="store_true", help="prune: only count")
    parser.add_argument(
        "--no-backup", action="store_true", help="prune: go without a recent backup"
    )
    args = parser.parse_args(argv)
    configure_logging("WARNING" if args.command == "status" else "INFO")
    config = load_config(args.config)
    after_days = prune_after_days(config) if args.after_days is None else max(args.after_days, 0)
    jobs_days = _jobs_days(config) if args.jobs_days is None else max(args.jobs_days, 0)
    try:
        targets = _targets(config, args.catalog, args.all)
    except CatalogError as exc:
        sys.exit(str(exc))
    backups = BackupSettings.from_config(config)
    for db in targets:
        if args.command == "prune" and not (args.dry_run or args.no_backup):
            try:
                backup = ensure_backup(db, backups, datetime.now(UTC))
            except BackupError as exc:
                sys.exit(f"{database_of(db)}: no recent backup and none could be written: {exc}")
            print(f"{database_of(db)}: backup {backup}")
        asyncio.run(
            run(args.command, db, after_days=after_days, jobs_days=jobs_days, dry_run=args.dry_run)
        )
