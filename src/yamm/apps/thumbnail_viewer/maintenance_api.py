"""Scheduled database maintenance of every catalog (``/api/maintenance``).

Each catalog keeps its own schedule in ``catalog_info`` (every ``maintenance_days`` from
``maintenance_hour`` on, server time; 0 days: only on demand). The server checks the
schedules of all catalogs, not only of the one in use, every few minutes and queues a
run (job kind ``db_maintenance``) on its own queue "Wartung", one catalog after another;
see :mod:`yamm.shared.db_maintenance` for what a run does. Runs are not stored: one
interrupted by a shutdown is simply due again. A run can be cancelled between two tables
and started at once from the catalog dialog.

At server start the scheduler first analyses every catalog whose statistics PostgreSQL
lost by stopping without a clean shutdown (:func:`restore_all_statistics`).
"""

import asyncio
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, status

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.manage_api import job_out
from yamm.apps.thumbnail_viewer.schemas import JobOut
from yamm.shared.catalogs import Catalog, CatalogError, read_catalog
from yamm.shared.db_maintenance import (
    MaintenanceProgress,
    maintain_catalog,
    maintenance_due,
    restore_statistics,
)
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobStatus
from yamm.shared.logging import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])

MAINTENANCE = "db_maintenance"
#: seconds between two checks of the schedules
CHECK_SECONDS = 600
#: a failed run is retried after this long at the earliest
RETRY_AFTER = timedelta(hours=6)


def local_now() -> datetime:
    """Return the server's local time (aware): the schedules' hours are read in it."""
    return datetime.now().astimezone()


def _jobs_of(state: AppState, database: str) -> list[Job]:
    """Return the maintenance jobs of ``database``, newest first."""
    return [j for j in state.maintenance_jobs.list() if j.params.get("database") == database]


async def _refresh_active(state: AppState, database: str) -> None:
    """Re-read the catalog in use after its run (the dialog shows the last run)."""
    if database != state.catalog.database:
        return
    found = await read_catalog(state.engine, database, default=state.catalog.default)
    if found is not None:
        state.context.catalog = found


def submit_maintenance(state: AppState, catalog: Catalog) -> Job:
    """Queue a run for ``catalog`` unless one is queued or running already."""
    for job in _jobs_of(state, catalog.database):
        if job.status in ACTIVE:
            return job
    if state.catalogs is not None:
        settings = state.catalogs.settings.settings_for(catalog.database)
    elif catalog.database == state.catalog.database:
        settings = state.database
    else:
        raise CatalogError(f"catalog {catalog.database!r} is not reachable from this server")
    progress = MaintenanceProgress()
    token = CancelToken()

    async def work() -> dict[str, object]:
        result = await maintain_catalog(
            settings, progress, token.check, prune_after_days=state.settings.prune_after_days
        )
        await _refresh_active(state, catalog.database)
        return result

    params = {"database": catalog.database, "name": catalog.name}
    return state.maintenance_jobs.submit(
        MAINTENANCE, params, work, progress=progress, cancel_token=token
    )


def due(catalog: Catalog, jobs: list[Job], now: datetime) -> bool:
    """Whether ``catalog`` needs a scheduled run (not while one is queued or after a failure)."""
    if not maintenance_due(
        catalog.maintenance_at, catalog.maintenance_days, catalog.maintenance_hour, now
    ):
        return False
    last = jobs[0] if jobs else None
    if last is None:
        return True
    if last.status in ACTIVE:
        return False
    # the outcome is recorded in catalog_info: a run that ended otherwise waits a while
    ended = last.finished_at or last.created_at
    return last.status == JobStatus.DONE or now - ended >= RETRY_AFTER


async def _catalogs(state: AppState) -> list[Catalog]:
    if state.catalogs is None:
        return [state.catalog]
    return await state.catalogs.list_catalogs()


async def check_schedules(state: AppState, now: datetime | None = None) -> list[Job]:
    """Queue a run for every catalog that is due; return the new jobs."""
    now = now or local_now()
    started: list[Job] = []
    for catalog in await _catalogs(state):
        if due(catalog, _jobs_of(state, catalog.database), now):
            log.info("scheduled maintenance of catalog %r", catalog.name)
            started.append(submit_maintenance(state, catalog))
    return started


async def restore_all_statistics(state: AppState) -> list[str]:
    """Analyse every catalog whose statistics the server lost; return their databases.

    PostgreSQL forgets its counters when it is not shut down cleanly (Docker or WSL
    stopped); autovacuum would then wait for thousands of changes before it analyses
    again. Checked once at server start, one catalog after another.
    """
    restored: list[str] = []
    for catalog in await _catalogs(state):
        if state.catalogs is not None:
            settings = state.catalogs.settings.settings_for(catalog.database)
        else:
            settings = state.database
        try:
            if await restore_statistics(settings):
                restored.append(catalog.database)
        except Exception:
            log.exception("could not check the statistics of %s", catalog.database)
    return restored


async def run_scheduler(state: AppState, check_seconds: float = CHECK_SECONDS) -> None:
    """Restore lost statistics, then check the schedules now and every ``check_seconds``."""
    try:
        await restore_all_statistics(state)
    except Exception:
        log.exception("could not check the statistics")
    while True:
        try:
            await check_schedules(state)
        except Exception:
            log.exception("maintenance schedule check failed")
        await asyncio.sleep(check_seconds)


@router.post("/{database}", status_code=status.HTTP_202_ACCEPTED)
async def start_maintenance(database: str, state: StateDep) -> JobOut:
    """Maintain the catalog in ``database`` now."""
    try:
        if state.catalogs is not None:
            catalog = await state.catalogs.find(database)
        elif database == state.catalog.database:
            catalog = state.catalog
        else:
            raise CatalogError(f"no catalog {database!r}")
        if catalog.database != database:
            raise CatalogError(f"no catalog {database!r}")
        return job_out(submit_maintenance(state, catalog))
    except CatalogError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
