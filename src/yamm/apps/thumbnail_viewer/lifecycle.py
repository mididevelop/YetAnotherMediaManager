"""Opening, closing and switching the catalog the server works on.

A catalog's context starts by restoring its interrupted jobs and starting its backup
schedule. Switching takes the new catalog's instance lock before the old context is
closed, so a failed switch (another server uses that catalog) leaves everything as it
was; it is refused while jobs are queued or running.
"""

import asyncio

from yamm.apps.thumbnail_viewer import backup_api, manage_api, upscale_api
from yamm.apps.thumbnail_viewer.deps import AppState, CatalogContext
from yamm.backup import database_of
from yamm.initdb import create_schema
from yamm.shared.catalogs import CatalogError
from yamm.shared.logging import get_logger

log = get_logger(__name__)


class CatalogBusyError(CatalogError):
    """Jobs of the catalog in use are queued or running."""


async def start_context(state: AppState) -> list[asyncio.Task[None]]:
    """Resume the active catalog's interrupted jobs and start its backup schedule."""
    await state.jobs.restore(manage_api.resumers(state) | backup_api.resumers())
    await state.upscale_jobs.restore(upscale_api.resumers(state))
    await state.duplicates.jobs.restore(state.duplicates.resumers())
    return [asyncio.create_task(backup_api.run_scheduler(state))]


async def open_initial(state: AppState) -> None:
    """Open the catalog of the settings at server start (default catalog if it is gone)."""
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
            context = CatalogContext(
                catalogs.settings_for(catalogs.default_database), state.cnn_factory
            )
            catalogs.set_active(catalogs.default_database)
    await state.open(context, start_context)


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
        await state.open(CatalogContext(settings, state.cnn_factory), start_context)
        await old.close()
        state.catalogs.settings.set_active(catalog.database)
        log.info("switched to catalog %r (%s)", catalog.name, catalog.database)
