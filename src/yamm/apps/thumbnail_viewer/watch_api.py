"""Folder watch endpoints (``/api/catalog/watch``) and its schedule.

The schedule checks the watched folders of the catalog in use at the start and then
every ``<Watch> IntervalMinutes`` (:mod:`.watch`); new images of a folder are imported by
a folder import job with ``files`` (marked ``watch``), followed by a check + thumbnail
run and the analyses. While such an import is queued or running, no new check starts.

A hotfolder (:mod:`.hotfolder`, catalog option) gets a ``hotfolder`` job instead: it
unpacks and sorts into the numbered folders, then queues the imports of the placed images.
"""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.hotfolder import process
from yamm.apps.thumbnail_viewer.manage_api import FOLDER_IMPORT, job_out, queue_folder_import
from yamm.apps.thumbnail_viewer.relocate import relocate_files
from yamm.apps.thumbnail_viewer.schemas import WatchFolderIn, WatchFolderOut, WatchStateOut
from yamm.apps.thumbnail_viewer.watch import (
    SETTLE_SECONDS,
    WatchError,
    add_watch_folder,
    check_folders,
    list_watch_folders,
    remove_watch_folder,
)
from yamm.shared.files import is_media
from yamm.shared.jobs import ACTIVE, Job, Resumer
from yamm.shared.logging import get_logger
from yamm.shared.media_api import allowed_path

log = get_logger(__name__)

router = APIRouter(prefix="/api/catalog/watch", tags=["folder watch"])

HOTFOLDER = "hotfolder"

#: one check at a time (schedule and "check now" share it)
_checking = asyncio.Lock()


@dataclass(slots=True)
class HotfolderProgress:
    """Outcome of a hotfolder run."""

    archives: int = 0
    images: int = 0
    duplicates: int = 0
    folders: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _watch_jobs(state: AppState) -> list[Job]:
    """Folder imports and hotfolder runs started by the watch, newest first."""
    return [
        j
        for j in state.jobs.list()
        if j.kind == HOTFOLDER or (j.kind == FOLDER_IMPORT and j.params.get("watch"))
    ]


def queue_hotfolder(state: AppState, folder: Path, settle: float = SETTLE_SECONDS) -> Job:
    """Queue unpacking and sorting the hotfolder ``folder``, then importing what it placed."""
    progress = HotfolderProgress()

    async def work() -> HotfolderProgress:
        report = await asyncio.to_thread(process, folder, state.catalog.folder_limit, settle)
        if report.moved:  # images lying in the hotfolder may be catalog images already
            async with state.session_factory() as session:
                moved = [(str(a), str(b)) for a, b in report.moved]
                await relocate_files(
                    session,
                    [m for m in moved if is_media(Path(m[0]))],
                    [m for m in moved if not is_media(Path(m[0]))],
                )
                await session.commit()
        progress.archives = len(report.archives)
        progress.images = report.images
        progress.duplicates = report.duplicates
        progress.errors = report.errors
        progress.folders = [str(f) for f in report.placed]
        for target, files in report.placed.items():
            images = [f for f in files if is_media(f)]
            if images:
                queue_folder_import(state, target, recursive=False, files=images)
        return progress

    params = {"folder": str(folder), "watch": True}
    return state.jobs.submit(HOTFOLDER, params, work, progress=progress)


def resumers() -> dict[str, Resumer]:
    """Fail an interrupted hotfolder run: the next check starts a new one."""
    return {HOTFOLDER: lambda job: None}


async def check_watched(state: AppState) -> list[Job]:
    """Check the watched folders and queue an import per folder with new images.

    Nothing is checked while an import of the watch is still queued or running.
    """
    async with _checking:
        if any(j.status in ACTIVE for j in _watch_jobs(state)):
            return []
        settings = state.settings
        hotfolders = state.catalog.uses_hotfolder and not state.catalog.protect_files
        checks = await check_folders(
            state.session_factory,
            skip=(settings.trash_dir,),
            hotfolders=hotfolders,
            raw=state.raw_media,
        )
        jobs = []
        for check in checks:
            if check.hot:
                if check.new:
                    log.info("hotfolder %s: %d to sort", check.folder, len(check.new))
                    jobs.append(queue_hotfolder(state, check.folder))
            elif check.new:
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
        hotfolder_job=next((job_out(j) for j in jobs if j.kind == HOTFOLDER), None),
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
