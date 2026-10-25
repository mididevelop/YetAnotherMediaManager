"""Folder watch endpoints (``/api/catalog/watch``) and its schedule.

The schedule checks the watched folders of the catalog in use at the start and then
every ``<Watch> IntervalMinutes`` (:mod:`.watch`); new images of a folder are imported by
a folder import job with ``files`` (marked ``watch``), followed by a check + thumbnail
run and the analyses. While such an import is queued or running, no new check starts.
"""

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.manage_api import FOLDER_IMPORT, job_out, queue_folder_import
from yamm.apps.thumbnail_viewer.schemas import WatchFolderIn, WatchFolderOut, WatchStateOut
from yamm.apps.thumbnail_viewer.watch import (
    WatchError,
    add_watch_folder,
    check_folders,
    list_watch_folders,
    remove_watch_folder,
)
from yamm.shared.jobs import ACTIVE, Job
from yamm.shared.logging import get_logger
from yamm.shared.media_api import allowed_path

log = get_logger(__name__)

router = APIRouter(prefix="/api/catalog/watch", tags=["folder watch"])

#: one check at a time (schedule and "check now" share it)
_checking = asyncio.Lock()


def _watch_jobs(state: AppState) -> list[Job]:
    """Folder imports started by the watch, newest first."""
    return [j for j in state.jobs.list() if j.kind == FOLDER_IMPORT and j.params.get("watch")]


async def check_watched(state: AppState) -> list[Job]:
    """Check the watched folders and queue an import per folder with new images.

    Nothing is checked while an import of the watch is still queued or running.
    """
    async with _checking:
        if any(j.status in ACTIVE for j in _watch_jobs(state)):
            return []
        settings = state.settings
        checks = await check_folders(state.session_factory, skip=(settings.trash_dir,))
        jobs = []
        for check in checks:
            if check.new:
                log.info("watched folder %s: %d new images", check.folder, len(check.new))
                jobs.append(queue_folder_import(state, check.folder, check.recursive, check.new))
        return jobs


async def run_watcher(state: AppState) -> None:
    """Check the watched folders at the start, then every ``watch_minutes`` (0: never)."""
    minutes = state.settings.watch_minutes
    if minutes <= 0:
        return
    while True:
        try:
            await check_watched(state)
        except Exception:
            log.exception("folder watch check failed")
        await asyncio.sleep(minutes * 60)


async def _state_out(state: AppState, session: SessionDep) -> WatchStateOut:
    folders = await list_watch_folders(session)
    jobs = _watch_jobs(state)
    return WatchStateOut(
        interval_minutes=state.settings.watch_minutes,
        folders=[
            WatchFolderOut(
                id=f.id,
                path=f.path,
                recursive=f.recursive,
                checked_at=f.checked_at,
                found=f.found,
                error=f.error,
            )
            for f in folders
        ],
        job=job_out(jobs[0]) if jobs else None,
    )


@router.get("")
async def watch_state(state: StateDep, session: SessionDep) -> WatchStateOut:
    """Return the watched folders, the interval and the newest import of the watch."""
    return await _state_out(state, session)


@router.post("")
async def watch(body: WatchFolderIn, state: StateDep, session: SessionDep) -> WatchStateOut:
    """Watch a folder below the media roots and check it right away.

    A folder that is not in the catalog yet is imported by this first check.
    """
    folder = allowed_path(state.settings.media, body.folder)
    if not await asyncio.to_thread(folder.is_dir):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
    try:
        await add_watch_folder(session, Path(folder), recursive=body.recursive)
    except WatchError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await check_watched(state)
    session.expire_all()  # the check noted its outcome in another session
    return await _state_out(state, session)


@router.delete("/{watch_id}")
async def unwatch(watch_id: int, state: StateDep, session: SessionDep) -> WatchStateOut:
    """Stop watching a folder; its images stay in the catalog."""
    if not await remove_watch_folder(session, watch_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown watched folder")
    return await _state_out(state, session)


@router.post("/check")
async def check_now(state: StateDep, session: SessionDep) -> WatchStateOut:
    """Check the watched folders now (queues imports of new images)."""
    await check_watched(state)
    session.expire_all()  # the check noted its outcome in another session
    return await _state_out(state, session)
