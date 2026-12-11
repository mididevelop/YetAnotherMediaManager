"""Background maintenance of the catalog: find missing files, pre-generate thumbnails.

Every catalog image is checked once per run (in a thread pool, the work is I/O and
Pillow bound): a vanished file gets ``missing = true`` (and is hidden by default), a file
that is back loses the flag (PNG/WebP variants of an export set whose JPEG is catalogued
are removed from the catalog first), present files get their thumbnails created in
advance so browsing never waits for Pillow, and images without any date get the file's
modification time (replaced later by a prompt's creation date, if one is linked). The
first run in a catalog renders the thumbnails of images that have to be turned upright
again (they were cached before thumbnails were turned).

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
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import UnidentifiedImageError
from sqlalchemy import DateTime, String, column, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.prompt_manager.cleanup import forget_vanished
from yamm.apps.thumbnail_viewer.catalog import FileDamage, mark_damage, mark_missing
from yamm.apps.thumbnail_viewer.models import (
    DAMAGE_TRUNCATED,
    DAMAGE_UNREADABLE,
    MEDIA_IMAGE,
    MEDIA_VIDEO,
    TAKEN_FILE,
    CatalogImage,
)
from yamm.apps.thumbnail_viewer.playback import remember_plan
from yamm.apps.thumbnail_viewer.removal import remove_variants
from yamm.apps.thumbnail_viewer.thumbnail_cache import (
    drop_thumbnails,
    image_thumbnail,
    prune_thumbnails,
)
from yamm.backup import database_of
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import affected_rows, create_engine, create_session_factory, table_of
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.exif import is_turned, read_exif
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import configure_logging, get_logger
from yamm.shared.thumbnails import (
    Thumbnail,
    lens_marker,
    prune_file_thumbnails,
    upright_marker,
)
from yamm.shared.video import PlaybackPlan, playback_plan, video_installed

if TYPE_CHECKING:
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

log = get_logger(__name__)

#: tile thumbnails are requested at 256 px (512 px only for very large tiles)
DEFAULT_SIZES = (256,)
CHUNK = 256

#: renders (or finds) the thumbnail of catalog image ``id`` showing ``path`` at ``size``
type ThumbnailTarget = Callable[[Path, int, int], Thumbnail]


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
    #: thumbnails deleted afterwards (images that left the catalog, vanished files)
    thumbnails_removed: int = 0
    #: images without a date that got the file's modification time
    dated: int = 0
    #: PNG/WebP variants of export sets removed from the catalog (their JPEG is in it)
    variants_removed: int = 0
    #: prompts whose sidecar was deleted on disk, removed from the database
    prompts_forgotten: int = 0
    #: RAW+JPEG pairs whose JPEG vanished (the RAW file is the entry alone now)
    companions_dropped: int = 0
    #: images without a lens that got one from their file's EXIF (once per catalog)
    lenses_named: int = 0
    #: videos imported before the import decided whether a browser plays them
    videos_checked: int = 0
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


def check_file(
    path: Path, image_ids: Sequence[int], thumbs: ThumbnailTarget, sizes: Sequence[int]
) -> _Outcome:
    """Check one file and create the missing thumbnails of its images (blocking).

    ``image_ids`` are the catalog images showing the file (Darktable versions share it).
    """
    try:
        modified = datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)
    except OSError:
        return _Outcome(exists=False)
    if not path.is_file():
        return _Outcome(exists=False)
    created = 0
    truncated = False
    try:
        for image_id in image_ids:
            for size in sizes:
                thumb = thumbs(path, image_id, size)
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


def _vanished_companions(companions: dict[str, str]) -> list[str]:
    """RAW files whose JPEG is gone while they are there (a lost drive drops nothing)."""
    return [
        raw for raw, jpeg in companions.items() if os.path.isfile(raw) and not os.path.exists(jpeg)
    ]


async def drop_vanished_companions(session: AsyncSession, companions: dict[str, str]) -> list[str]:
    """Forget the JPEG of pairs whose JPEG vanished; return their RAW files (caller commits).

    ``companions`` maps RAW file → JPEG. The RAW file stays the entry; the caller drops
    its thumbnails (they show the JPEG), so they are rendered from the RAW preview.
    """
    gone = await asyncio.to_thread(_vanished_companions, companions)
    for raw in gone:
        log.warning("the JPEG %s of %s is gone; the RAW file stands alone", companions[raw], raw)
    for start in range(0, len(gone), CHUNK):
        await session.execute(
            update(CatalogImage)
            .where(CatalogImage.path.in_(gone[start : start + CHUNK]))
            .values(companion_path=None)
            .execution_options(synchronize_session=False)
        )
    return gone


async def _date_from_files(session: AsyncSession, dates: dict[str, datetime]) -> int:
    """Give images at these paths without any date their file's modification time."""
    if not dates:
        return 0
    table = table_of(CatalogImage)
    data = values(column("file", String), column("taken", DateTime), name="file_dates").data(
        list(dates.items())
    )
    result = await session.execute(
        update(table)
        .where(table.c.path == data.c.file, table.c.taken_at.is_(None))
        .values(taken_at=data.c.taken, taken_source=TAKEN_FILE)
    )
    return affected_rows(result)


async def _lenses_from_files(session: AsyncSession, lenses: dict[str, str]) -> int:
    """Give images at these paths without a lens the one their file names."""
    if not lenses:
        return 0
    table = table_of(CatalogImage)
    data = values(column("file", String), column("lens", String), name="file_lenses").data(
        list(lenses.items())
    )
    result = await session.execute(
        update(table)
        .where(table.c.path == data.c.file, table.c.lens.is_(None))
        .values(lens=data.c.lens)
    )
    return affected_rows(result)


def _lens_of(path: Path) -> str | None:
    """Return the lens the file's EXIF names (``LensModel``, ``LensSpecification``)."""
    try:
        return read_exif(path).lens
    except Exception:  # noqa: BLE001 - a file the EXIF readers choke on has no lens
        return None


async def run_maintenance(
    session_factory: async_sessionmaker[AsyncSession],
    cache_dir: Path,
    database: str,
    *,
    sizes: Sequence[int] = DEFAULT_SIZES,
    workers: int | None = None,
    progress: MaintenanceProgress | None = None,
    cancel: CancelToken | None = None,
) -> MaintenanceProgress:
    """Check all catalog files, update ``missing`` flags and fill the thumbnail cache.

    ``cache_dir`` is the thumbnail cache, ``database`` names the catalog's folder in it.
    Pass ``sizes=()`` to only check files. Flags are committed after every chunk, so an
    interrupted run keeps what it found. Afterwards prompts whose sidecar was deleted are
    forgotten, and the thumbnails of images no longer in the catalog and of vanished files
    of the folder view are deleted. Once per catalog the images without a lens get the one
    their file's EXIF names (also after ``LensSpecification``, see ``lens_marker``).
    Videos imported before the import decided it learn whether a browser plays them.
    ``cancel`` stops the run between chunks (the clean-up afterwards is left out).
    """
    progress = progress or MaintenanceProgress()
    start = time.perf_counter()

    def thumbs(path: Path, image_id: int, size: int) -> Thumbnail:
        companion = companions.get(str(path))
        return image_thumbnail(
            path, cache_dir, database, image_id, size, Path(companion) if companion else None
        )

    # once per catalog: thumbnails cached before images were turned upright go
    upright = upright_marker(cache_dir, database)
    turn = not upright.exists()
    # once per catalog: lenses of images imported before they were named from the EXIF
    lens_done = lens_marker(cache_dir, database)
    name_lenses = not lens_done.exists()
    lenses: dict[str, str] = {}
    plans: dict[str, PlaybackPlan] = {}

    def check(path: str) -> _Outcome:
        if turn and is_turned(Path(path)):
            drop_thumbnails(cache_dir, database, ids[path])
        outcome = check_file(Path(path), ids[path], thumbs, sizes)
        if name_lenses and path in lensless and outcome.exists:
            if (lens := _lens_of(Path(path))) is not None:
                lenses[path] = lens
        if path in unplanned and outcome.exists:
            try:
                plans[path] = playback_plan(Path(path))
            except OSError as exc:
                log.warning("cannot tell whether a browser plays %s: %s", path, exc)
        return outcome

    async with session_factory() as session:
        progress.variants_removed = await remove_variants(session)
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(
                    CatalogImage.id,
                    CatalogImage.path,
                    CatalogImage.missing,
                    CatalogImage.taken_at.is_(None),
                    CatalogImage.companion_path,
                    CatalogImage.lens.is_(None) & (CatalogImage.media_type == MEDIA_IMAGE),
                    CatalogImage.video_playback.is_(None)
                    & (CatalogImage.media_type == MEDIA_VIDEO),
                ).order_by(CatalogImage.path, CatalogImage.id)
            )
        ).all()
    # Darktable versions of one file share the path: check each file once.
    flags: dict[str, bool] = {}
    ids: dict[str, list[int]] = {}
    undated: set[str] = set()
    companions: dict[str, str] = {}
    lensless: set[str] = set()
    unplanned: set[str] = set()
    for image_id, path, missing, no_date, companion, no_lens, no_plan in rows:
        if no_lens:
            lensless.add(path)
        if no_plan and video_installed():
            unplanned.add(path)
        if companion is not None:
            companions[path] = companion
        flags[path] = flags.get(path, True) and missing
        ids.setdefault(path, []).append(image_id)
        if no_date:
            undated.add(path)
    progress.total = len(flags)

    with ThreadPoolExecutor(workers or default_workers(), "yamm-maintenance") as pool:
        for chunk in batched(flags.items(), CHUNK, strict=False):
            if cancel is not None:
                cancel.check()
            progress.current = chunk[0][0]
            outcomes = await asyncio.to_thread(
                lambda chunk=chunk: list(pool.map(lambda item: check(item[0]), chunk))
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
            named = {p: lenses.pop(p) for p, _ in chunk if p in lenses}
            planned = {p: plans.pop(p) for p, _ in chunk if p in plans}
            if now_missing or back or dates or damages or named or planned:
                async with session_factory() as session:
                    progress.lenses_named += await _lenses_from_files(session, named)
                    progress.videos_checked += await remember_plan(session, planned)
                    progress.newly_missing += await mark_missing(session, now_missing, True)
                    progress.found_again += await mark_missing(session, back, False)
                    progress.dated += await _date_from_files(session, dates)
                    progress.damage_changed += await mark_damage(session, damages)
                    await session.commit()
            progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    if turn:  # all files were checked (a cancelled run raised before)
        upright.parent.mkdir(parents=True, exist_ok=True)
        upright.touch()
    if name_lenses:
        lens_done.parent.mkdir(parents=True, exist_ok=True)
        lens_done.touch()
    async with session_factory() as session:
        progress.prompts_forgotten = await forget_vanished(session)
        alone = await drop_vanished_companions(session, companions)
        await session.commit()
    progress.companions_dropped = len(alone)
    if alone:
        await asyncio.to_thread(
            drop_thumbnails, cache_dir, database, [i for raw in alone for i in ids.get(raw, [])]
        )
    # the ids as they are now: images imported meanwhile keep their thumbnails
    async with session_factory() as session:
        known = set((await session.scalars(select(CatalogImage.id))).all())
    progress.thumbnails_removed = await asyncio.to_thread(
        lambda: prune_thumbnails(cache_dir, database, known) + prune_file_thumbnails(cache_dir)
    )
    progress.seconds = round(time.perf_counter() - start, 1)
    log.info("catalog maintenance done: %s", progress)
    return progress


async def _report_until_done(progress: MaintenanceProgress, task: asyncio.Task[Any]) -> None:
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
                database_of(settings.database),
                sizes=settings.pregen_sizes if thumbnails else (),
                workers=workers or settings.maintenance_workers,
                progress=progress,
            )
        )
        await _report_until_done(progress, task)
        result = await task
        await analyze_changed(engine)
        return result
    finally:
        await engine.dispose()


@friendly_errors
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
        f"{p.dated} Bilder mit Dateidatum datiert, "
        f"{p.thumbnails_removed} alte Vorschaubilder gelöscht, "
        f"{p.prompts_forgotten} Prompts ohne Datei vergessen"
        + (f", {p.lenses_named} Objektive aus den Dateien nachgetragen" if p.lenses_named else "")
    )
