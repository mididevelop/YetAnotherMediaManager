"""Emptying the trash folder (``/api/trash``, ``specs/papierkorb.md``).

Deleted files only move into the trash folder; this deletes them for good: the day folders
chosen in the UI, or by themselves those older than ``keep_days`` once the schedule is
switched on (off by default). The trash belongs to the installation, not to a catalog, so
the job (kind ``trash_empty``) runs on the server's queue "Wartung".

Nothing is deleted while a media folder lies in the trash folder
(:func:`~yamm.shared.trash.unsafe_reason`), and a day folder that holds an image of any
catalog stays.
"""

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.manage_api import job_out
from yamm.apps.thumbnail_viewer.schemas import (
    JobOut,
    TrashDayOut,
    TrashEmptyIn,
    TrashOptionsModel,
    TrashStateOut,
)
from yamm.shared.database import create_engine, create_session_factory
from yamm.shared.jobs import ACTIVE, CancelToken, Job
from yamm.shared.logging import get_logger
from yamm.shared.trash import (
    TrashOptions,
    TrashProgress,
    day_of,
    delete_day,
    expired,
    list_days,
    unsafe_reason,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/trash", tags=["trash"])

TRASH_EMPTY = "trash_empty"
#: seconds between two checks of the schedule
CHECK_SECONDS = 600
#: the schedule deletes at most this often (also after a failure)
RUN_EVERY = timedelta(hours=24)

_BELOW = text("SELECT path FROM catalog_images WHERE starts_with(path, :folder)")


def _trash_dir(state: AppState) -> Path:
    return state.settings.trash_dir.expanduser().resolve()


def trash_jobs(state: AppState) -> list[Job]:
    """Return the jobs emptying the trash, newest first."""
    return [j for j in state.maintenance_jobs.list() if j.kind == TRASH_EMPTY]


async def _catalog_days(state: AppState, trash: Path) -> set[str]:
    """Return the names of the day folders that hold an image of any catalog.

    Raises when a catalog cannot be read: then nothing is deleted.
    """
    found: list[str] = []
    below = {"folder": f"{trash}/"}
    async with state.session_factory() as session:
        found += await session.scalars(_BELOW, below)
    if state.catalogs is not None:
        for catalog in await state.catalogs.list_catalogs():
            if catalog.database == state.catalog.database:
                continue
            engine = create_engine(state.catalogs.settings.settings_for(catalog.database))
            try:
                async with create_session_factory(engine)() as session:
                    found += await session.scalars(_BELOW, below)
            finally:
                await engine.dispose()
    return {Path(path).relative_to(trash).parts[0] for path in found}


async def _empty(
    state: AppState, folders: Sequence[str], progress: TrashProgress, token: CancelToken
) -> dict[str, Any]:
    """Work of the job: delete these day folders, the ones holding catalog images stay."""
    trash = _trash_dir(state)
    if (reason := unsafe_reason(trash, state.settings.roots)) is not None:
        raise RuntimeError(reason)
    used = await _catalog_days(state, trash)
    chosen = set(folders)
    days = [d for d in await asyncio.to_thread(list_days, trash) if d.path.name in chosen]
    progress.total = sum(d.files for d in days if d.path.name not in used)
    deleted: list[str] = []
    for day in days:
        token.check()
        if day.path.name in used:
            progress.errors.append(f"{day.path}: enthält Katalogbilder, bleibt")
            continue
        if await asyncio.to_thread(delete_day, day.path, progress, token.check):
            deleted.append(day.path.name)
    progress.current = None
    log.info("trash: %d day folders deleted, %d bytes freed", len(deleted), progress.freed)
    return {
        "folders": deleted,
        "files": progress.done,
        "freed": progress.freed,
        "errors": progress.errors,
    }


def submit_empty(state: AppState, folders: Sequence[str], *, auto: bool = False) -> Job:
    """Queue deleting the day folders called ``folders`` for good."""
    progress, token = TrashProgress(), CancelToken()
    return state.maintenance_jobs.submit(
        TRASH_EMPTY,
        {"folders": list(folders), "auto": auto},
        lambda: _empty(state, folders, progress, token),
        progress=progress,
        cancel_token=token,
    )


async def check_schedule(state: AppState, today: date | None = None) -> Job | None:
    """Queue deleting the expired day folders if the schedule is on and it is time."""
    options = state.settings.trash.options()
    if not options.auto:
        return None
    jobs = trash_jobs(state)
    if any(j.status in ACTIVE for j in jobs):
        return None
    last = next((j for j in jobs if j.params.get("auto")), None)
    if last is not None and datetime.now(UTC) - last.created_at < RUN_EVERY:
        return None
    days = await asyncio.to_thread(list_days, _trash_dir(state))
    old = expired(days, options.keep_days, today or date.today())
    if not old:
        return None
    log.info("trash: deleting %d day folders older than %d days", len(old), options.keep_days)
    return submit_empty(state, [d.path.name for d in old], auto=True)


async def run_scheduler(state: AppState, check_seconds: float = CHECK_SECONDS) -> None:
    """Check the schedule now and every ``check_seconds``."""
    while True:
        try:
            await check_schedule(state)
        except Exception:
            log.exception("trash schedule check failed")
        await asyncio.sleep(check_seconds)


def _state_out(state: AppState) -> TrashStateOut:
    trash, today = _trash_dir(state), date.today()
    options = state.settings.trash.options()
    last = next(iter(trash_jobs(state)), None)
    return TrashStateOut(
        directory=str(trash),
        options=TrashOptionsModel(auto=options.auto, keep_days=options.keep_days),
        days=[
            TrashDayOut(name=d.path.name, age=d.age(today), files=d.files, size=d.size)
            for d in list_days(trash)
        ],
        job=job_out(last) if last else None,
        persisted=state.settings.trash.state_file is not None,
        blocked=unsafe_reason(trash, state.settings.roots),
    )


@router.get("")
async def trash_state(state: StateDep) -> TrashStateOut:
    """Return the trash's day folders (oldest first), the options and the latest job."""
    return await asyncio.to_thread(_state_out, state)


@router.put("/options")
async def save_options(body: TrashOptionsModel, state: StateDep) -> TrashStateOut:
    """Switch the schedule on or off and set after how many days it deletes."""
    options = TrashOptions(auto=body.auto, keep_days=body.keep_days)
    await asyncio.to_thread(state.settings.trash.save_options, options)
    return await asyncio.to_thread(_state_out, state)


@router.post("/empty", status_code=status.HTTP_202_ACCEPTED)
async def empty_trash(body: TrashEmptyIn, state: StateDep) -> JobOut:
    """Delete these day folders for good (as listed by ``GET /api/trash``)."""
    if unknown := [name for name in body.folders if day_of(name) is None]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"no day folders: {', '.join(unknown)}"
        )
    if (reason := unsafe_reason(_trash_dir(state), state.settings.roots)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    if any(j.status in ACTIVE for j in trash_jobs(state)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Der Papierkorb wird schon geleert")
    return job_out(submit_empty(state, body.folders))
