"""Background maintenance of the catalog: find missing files, pre-generate thumbnails.

Every catalog image is checked once per run (in a thread pool, the work is I/O and
Pillow bound): a vanished file gets ``missing = true`` (and is hidden by default), a file
that is back loses the flag, present files get their thumbnails created in advance so
browsing never waits for Pillow, and images without any date get the file's
modification time (replaced later by a prompt's creation date, if one is linked).

Decoding a file for its thumbnails also tells whether it is damaged: a truncated file
still gets a thumbnail (decoded tolerantly) and ``file_damage = truncated``, a file that
cannot be read at all gets ``unreadable`` and is decoded again by every run (no thumbnail
is cached), so a repaired or replaced file loses the flag. Files whose thumbnails are
cached are not decoded and keep their state; a replaced file has a new modification time
and thus new thumbnails.
"""

import argparse
import asyncio
import os
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import UnidentifiedImageError
from sqlalchemy import DateTime, String, column, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.catalog import FileDamage, mark_damage, mark_missing
from yamm.apps.thumbnail_viewer.models import (
    DAMAGE_TRUNCATED,
    DAMAGE_UNREADABLE,
    TAKEN_FILE,
    CatalogImage,
)
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.config import load_default_config
from yamm.shared.database import create_engine, create_session_factory
from yamm.shared.logging import configure_logging, get_logger
from yamm.shared.thumbnails import ensure_thumbnail

if TYPE_CHECKING:
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

log = get_logger(__name__)

#: tile thumbnails are requested at 256 px (512 px only for very large tiles)
DEFAULT_SIZES = (256,)
CHUNK = 256


def default_workers() -> int:
    """Leave half of the CPUs to the server and the desktop."""
    return max(1, (os.cpu_count() or 2) // 2)


@dataclass(slots=True)
class MaintenanceProgress:
    """Live counters of a maintenance run."""

    total: int = 0
    checked: int = 0
    missing: int = 0
    newly_missing: int = 0
    found_again: int = 0
    thumbnails_created: int = 0
    #: files that cannot be read at all (no thumbnail)
    thumbnail_errors: int = 0
    #: files that end too early (thumbnail with a grey part)
    truncated: int = 0
    #: catalog rows whose damage mark was set, changed or removed by this run
    damage_changed: int = 0
    #: images without a date that got the file's modification time
    dated: int = 0
    seconds: float = 0.0
    current: str | None = None


@dataclass(frozen=True, slots=True)
class _Outcome:
    exists: bool
    created: int = 0
    error: str | None = None
    modified: datetime | None = None
    #: what decoding found; ``None`` when nothing was decoded (thumbnails cached)
    damage: FileDamage | None = None


def check_file(path: Path, cache_dir: Path, sizes: Sequence[int]) -> _Outcome:
    """Check one file and create its missing thumbnails (blocking)."""
    try:
        modified = datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)
    except OSError:
        return _Outcome(exists=False)
    if not path.is_file():
        return _Outcome(exists=False)
    created = 0
    truncated = False
    try:
        for size in sizes:
            thumb = ensure_thumbnail(path, cache_dir, (size, size))
            created += thumb.created
            truncated |= thumb.truncated
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        error = f"{type(exc).__name__}: {exc}"
        return _Outcome(
            exists=True,
            created=created,
            error=error,
            modified=modified,
            damage=FileDamage(DAMAGE_UNREADABLE, error),
        )
    damage = None
    if created:
        damage = FileDamage.decoded(truncated)
    return _Outcome(exists=True, created=created, modified=modified, damage=damage)


async def _date_from_files(session: AsyncSession, dates: dict[str, datetime]) -> int:
    """Give images at these paths without any date their file's modification time."""
    if not dates:
        return 0
    table = CatalogImage.__table__
    data = values(column("file", String), column("taken", DateTime), name="file_dates").data(
        list(dates.items())
    )
    result = await session.execute(
        update(table)
        .where(table.c.path == data.c.file, table.c.taken_at.is_(None))
        .values(taken_at=data.c.taken, taken_source=TAKEN_FILE)
    )
    return result.rowcount or 0


async def run_maintenance(
    session_factory: async_sessionmaker[AsyncSession],
    cache_dir: Path,
    *,
    sizes: Sequence[int] = DEFAULT_SIZES,
    workers: int | None = None,
    progress: MaintenanceProgress | None = None,
) -> MaintenanceProgress:
    """Check all catalog files, update ``missing`` flags and fill the thumbnail cache.

    Pass ``sizes=()`` to only check files. Flags are committed after every chunk, so an
    interrupted run keeps what it found.
    """
    progress = progress or MaintenanceProgress()
    start = time.perf_counter()
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(
                    CatalogImage.path, CatalogImage.missing, CatalogImage.taken_at.is_(None)
                ).order_by(CatalogImage.path)
            )
        ).all()
    # Darktable versions of one file share the path: check each file once.
    flags: dict[str, bool] = {}
    undated: set[str] = set()
    for path, missing, no_date in rows:
        flags[path] = flags.get(path, True) and missing
        if no_date:
            undated.add(path)
    progress.total = len(flags)

    with ThreadPoolExecutor(workers or default_workers(), "yamm-maintenance") as pool:
        for chunk in batched(flags.items(), CHUNK, strict=False):
            progress.current = chunk[0][0]
            outcomes = await asyncio.to_thread(
                lambda chunk=chunk: list(
                    pool.map(lambda item: check_file(Path(item[0]), cache_dir, sizes), chunk)
                )
            )
            now_missing, back = [], []
            dates: dict[str, datetime] = {}
            damages: dict[str, FileDamage] = {}
            for (path, was_missing), outcome in zip(chunk, outcomes, strict=True):
                if path in undated and outcome.modified is not None:
                    dates[path] = outcome.modified
                progress.checked += 1
                progress.thumbnails_created += outcome.created
                if outcome.damage is not None:
                    damages[path] = outcome.damage
                if outcome.error:
                    progress.thumbnail_errors += 1
                    log.warning("thumbnail failed for %s: %s", path, outcome.error)
                elif outcome.damage is not None and outcome.damage.damage == DAMAGE_TRUNCATED:
                    progress.truncated += 1
                    log.warning("truncated file (thumbnail with a grey part): %s", path)
                if not outcome.exists:
                    progress.missing += 1
                    if not was_missing:
                        now_missing.append(path)
                elif was_missing:
                    back.append(path)
            if now_missing or back or dates or damages:
                async with session_factory() as session:
                    progress.newly_missing += await mark_missing(session, now_missing, True)
                    progress.found_again += await mark_missing(session, back, False)
                    progress.dated += await _date_from_files(session, dates)
                    progress.damage_changed += await mark_damage(session, damages)
                    await session.commit()
            progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    log.info("catalog maintenance done: %s", progress)
    return progress


async def _report_until_done(progress: MaintenanceProgress, task: asyncio.Task) -> None:
    while not task.done():
        await asyncio.wait({task}, timeout=5)
        if progress.total:
            print(
                f"{progress.checked}/{progress.total} geprüft · {progress.missing} fehlen · "
                f"{progress.thumbnails_created} Vorschaubilder erzeugt",
                flush=True,
            )


async def _main(
    settings: ThumbnailViewerSettings, thumbnails: bool, workers: int | None
) -> MaintenanceProgress:
    engine = create_engine(settings.database)
    progress = MaintenanceProgress()
    try:
        task = asyncio.create_task(
            run_maintenance(
                create_session_factory(engine),
                settings.cache_dir,
                sizes=settings.pregen_sizes if thumbnails else (),
                workers=workers or settings.maintenance_workers,
                progress=progress,
            )
        )
        await _report_until_done(progress, task)
        return await task
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    """``yamm-catalog-check``: find missing files and pre-generate thumbnails."""
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--no-thumbnails", action="store_true", help="only check the files")
    parser.add_argument("-w", "--workers", type=int, help="threads (default: half the CPUs)")
    add_catalog_argument(parser)
    args = parser.parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    settings = replace(
        ThumbnailViewerSettings.from_config(config), database=cli_database(config, args.catalog)
    )
    p = asyncio.run(_main(settings, not args.no_thumbnails, args.workers))
    print(
        f"{p.checked} Dateien geprüft in {p.seconds} s: {p.missing} fehlen "
        f"({p.newly_missing} neu, {p.found_again} wieder da), "
        f"{p.thumbnails_created} Vorschaubilder erzeugt, {p.thumbnail_errors} nicht lesbar, "
        f"{p.truncated} abgeschnitten, "
        f"{p.dated} Bilder mit Dateidatum datiert"
    )
