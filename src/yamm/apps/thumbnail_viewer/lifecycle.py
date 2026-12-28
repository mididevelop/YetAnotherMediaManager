"""Opening, closing and switching the catalog the server works on.

A catalog's context starts by restoring its interrupted jobs and starting its backup
schedule. Switching takes the new catalog's instance lock before the old context is
closed, so a failed switch (another server uses that catalog) leaves everything as it
was; it is refused while jobs are queued or running.
"""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import make_url
from sqlalchemy.exc import DBAPIError

from yamm.apps.thumbnail_viewer import (
    backup_api,
    exchange_api,
    files_api,
    manage_api,
    rename_api,
    upscale_api,
    video_upscale,
    watch_api,
)
from yamm.apps.thumbnail_viewer.catalog import unreachable_folders
from yamm.apps.thumbnail_viewer.deps import AppState
from yamm.apps.thumbnail_viewer.thumbnail_cache import prune_catalogs
from yamm.backup import database_of
from yamm.initdb import create_schema
from yamm.shared.catalogs import CatalogError
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import lock_holder
from yamm.shared.logging import get_logger
from yamm.shared.media import in_container
from yamm.shared.thumbnails import remove_legacy_thumbnails

log = get_logger(__name__)


class CatalogBusyError(CatalogError):
    """Jobs of the catalog in use are queued or running."""


async def start_context(state: AppState) -> list[asyncio.Task[None]]:
    """Resume the active catalog's interrupted jobs, start its backup schedule and watch.

    Finished jobs older than ``job_keep_days`` are deleted first. Videos of which nobody
    looked yet whether a browser plays them are looked at in a job, files whose size is not
    stored yet are measured in another.
    """
    await prune_jobs(state)
    await state.jobs.restore(
        manage_api.resumers(state)
        | backup_api.resumers()
        | files_api.resumers()
        | exchange_api.resumers(state)
        | rename_api.resumers()
        | watch_api.resumers()
    )
    await state.upscale_jobs.restore(upscale_api.resumers(state) | video_upscale.resumers(state))
    # the semantic search's analysis shares the duplicate finder's queue
    await state.duplicates.jobs.restore(state.duplicates.resumers() | state.search.resumers())
    await state.search.phrase_jobs.restore(state.search.phrase_resumers())
    await state.captions.jobs.restore(state.captions.resumers())
    await check_videos(state)
    await check_sizes(state)
    return [
        asyncio.create_task(backup_api.run_scheduler(state)),
        asyncio.create_task(warn_unreachable(state)),
        asyncio.create_task(watch_api.run_watcher(state)),
    ]


async def check_videos(state: AppState) -> None:
    """Queue looking at videos imported before the import decided how they are played."""
    try:
        await manage_api.queue_video_check(state)
    except Exception:
        log.exception("could not look for videos to check")


async def check_sizes(state: AppState) -> None:
    """Queue measuring images imported before the catalog stored file sizes."""
    try:
        await manage_api.queue_size_check(state)
    except Exception:
        log.exception("could not look for files to measure")


async def prune_jobs(state: AppState) -> None:
    """Delete finished jobs older than ``<Jobs> KeepDays`` from the catalog's database."""
    days = state.settings.job_keep_days
    if days <= 0:
        return
    try:
        removed = await state.context.job_store.delete_finished(
            datetime.now(UTC) - timedelta(days=days)
        )
    except Exception:
        log.exception("could not delete old jobs")
        return
    if removed:
        log.info("deleted %d finished jobs older than %d days", removed, days)


async def warn_unreachable(state: AppState) -> None:
    """Log catalog folders that cannot be reached (e.g. not mounted into the container)."""
    try:
        async with state.session_factory() as session:
            found = await unreachable_folders(session)
    except Exception:
        log.exception("could not check the catalog folders")
        return
    hint = _mount_hint()
    for folder in found:
        log.warning(
            "catalog %r: %s is not reachable (%d images below it); %s",
            state.catalog.name,
            folder.path,
            folder.images,
            hint,
        )


def _mount_hint() -> str:
    """Say what to do about a folder that is not there."""
    if in_container():
        return "mount it in docker-compose.override.yml"
    return "is the drive connected?"


def missing_roots(roots: Iterable[Path]) -> list[Path]:
    """Return the media roots that are no folder (blocking)."""
    return [root for root in roots if not root.is_dir()]


async def warn_missing_roots(state: AppState) -> None:
    """Log ``<Media> Root`` entries that do not exist (e.g. not mounted into the container)."""
    for root in await asyncio.to_thread(missing_roots, state.settings.roots):
        log.warning("media root %s does not exist: %s", root, _mount_hint())


async def open_initial(state: AppState) -> None:
    """Open the catalog of the settings at server start (default catalog if it is gone)."""
    await warn_missing_roots(state)
    context = state.context
    if state.catalogs is not None:
        catalogs = state.catalogs.settings
        if not await state.catalogs.exists(database_of(context.database)):
            log.warning(
                "catalog database %r does not exist; using %r",
                database_of(context.database),
                catalogs.default_database,
            )
            await context.engine.dispose()
            context = state.new_context(catalogs.settings_for(catalogs.default_database))
            catalogs.set_active(catalogs.default_database)
    await state.open(context, start_context)
    await tidy_thumbnails(state)


async def tidy_thumbnails(state: AppState) -> None:
    """Drop thumbnails of the old flat cache layout and of catalogs deleted meanwhile."""
    cache = state.settings.cache_dir
    try:
        if legacy := await asyncio.to_thread(remove_legacy_thumbnails, cache):
            log.info("removed %d thumbnails of the old cache layout", legacy)
        if state.catalogs is not None:
            databases = [c.database for c in await state.catalogs.list_catalogs()]
            await asyncio.to_thread(prune_catalogs, cache, databases)
    except Exception:
        log.exception("could not tidy the thumbnail cache")


async def preflight(database: DatabaseSettings, *, check_lock: bool = True) -> str | None:
    """Say why the server cannot start on ``database`` (``None``: it can try).

    Turns the common failures into one line instead of a traceback: PostgreSQL not
    reachable, or (``check_lock``) another server using the catalog. Anything else (e.g. a catalog
    that is gone) is left to the start itself.
    """
    url = make_url(database.url)
    engine = create_engine(database)
    try:
        holder = await lock_holder(engine)
    except OSError as exc:
        return (
            f"PostgreSQL not reachable at {url.host}:{url.port or 5432} ({exc}); is it running? "
            "Start it with: docker compose up -d"
        )
    except DBAPIError:
        return None
    finally:
        await engine.dispose()
    if check_lock and holder is not None:
        return (
            f"catalog {url.database!r} is already used by {holder}; stop that server first "
            "(container: docker compose --profile app stop yamm) or start this one with "
            "--catalog on another catalog"
        )
    return None


async def switch_catalog(state: AppState, database: str) -> None:
    """Make ``database`` the catalog in use (see the module docstring)."""
    if state.catalogs is None:
        raise CatalogError("catalogs are not configured for this server")
    async with state.switching:
        if database == state.catalog.database:
            return
        if busy := state.context.active_jobs():
            kinds = ", ".join(sorted({j.kind for j in busy}))
            raise CatalogBusyError(f"jobs still running ({kinds}): wait or cancel them first")
        catalog = await state.catalogs.find(database)
        settings = state.catalogs.settings.settings_for(catalog.database)
        await create_schema(settings)  # an older catalog gets the newer migrations
        old = state.context
        await state.open(state.new_context(settings), start_context)
        await old.close()
        state.catalogs.settings.set_active(catalog.database)
        log.info("switched to catalog %r (%s)", catalog.name, catalog.database)
