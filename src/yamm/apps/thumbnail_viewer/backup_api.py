"""Database backups run by the server (``/api/backup``) and their schedule.

A backup is a catalog job (kind ``backup``): :func:`yamm.backup.create_backup` writes a
``pg_dump`` archive into the folder chosen in the UI, then old archives are pruned. The
scheduler checks every few minutes whether the newest backup is older than the interval.
Restoring stays a command (``yamm-restore``), as it replaces the database the server uses;
a test restore into a scratch database (job kind ``backup_verify``) is safe and offered in
the UI.
"""

import asyncio
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, status

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.manage_api import job_out
from yamm.apps.thumbnail_viewer.schemas import (
    BackupDirsOut,
    BackupFileOut,
    BackupOptionsIn,
    BackupOptionsOut,
    BackupStateOut,
    JobOut,
)
from yamm.backup import (
    ARCHIVE_RE,
    BackupFile,
    BackupOptions,
    create_backup,
    database_of,
    find_tools,
    list_backups,
    prune,
    read_info,
    record_verification,
    restorable,
    verify_restore,
)
from yamm.shared.jobs import ACTIVE, Job, Resumer
from yamm.shared.logging import get_logger

log = get_logger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])

BACKUP = "backup"
BACKUP_VERIFY = "backup_verify"
#: seconds between two checks of the schedule
CHECK_SECONDS = 600
#: a failed backup is retried after this long at the earliest
RETRY_AFTER = timedelta(hours=1)


async def _run_backup(state: AppState) -> dict[str, object]:
    """Work of a backup job: dump, then prune the oldest archives."""
    options = state.settings.backup.options()
    tools = await asyncio.to_thread(find_tools, state.settings.backup)
    backup = await asyncio.to_thread(
        create_backup,
        tools,
        state.database,
        options.directory,
        embeddings=options.embeddings,
    )
    database = database_of(state.database)
    deleted = await asyncio.to_thread(prune, options.directory, options.keep, database)
    return {
        "file": str(backup.path),
        "size": backup.size,
        "embeddings": options.embeddings,
        "deleted": [p.name for p in deleted],
    }


def submit_backup(state: AppState) -> Job:
    """Queue a backup unless one is already queued or running."""
    if (job := state.pending(BACKUP)) is not None:
        return job
    options = state.settings.backup.options()
    params = {"directory": str(options.directory), "embeddings": options.embeddings}
    return state.jobs.submit(BACKUP, params, lambda: _run_backup(state))


async def _run_verify(state: AppState, archive: Path) -> dict[str, object]:
    """Work of a verify job: restore the archive into a scratch database and check it."""
    tools = await asyncio.to_thread(find_tools, state.settings.backup)
    info = read_info(archive)
    result = await asyncio.to_thread(verify_restore, tools, state.database, archive, info)
    await asyncio.to_thread(record_verification, archive, info)
    return {"file": archive.name, "revision": result.revision, "images": result.images}


def submit_verify(state: AppState, archive: Path) -> Job:
    """Queue a test restore of ``archive`` unless one is already queued or running."""
    if (job := state.pending(BACKUP_VERIFY)) is not None:
        return job
    return state.jobs.submit(
        BACKUP_VERIFY, {"file": archive.name}, lambda: _run_verify(state, archive)
    )


def resumers() -> dict[str, Resumer]:
    """Fail interrupted backups instead of resuming them: the schedule makes a new one."""
    return {BACKUP: lambda job: None, BACKUP_VERIFY: lambda job: None}


def last_job(state: AppState, kind: str = BACKUP) -> Job | None:
    """Return the newest job of ``kind`` (the backup job by default)."""
    return next((j for j in state.jobs.list() if j.kind == kind), None)


def backup_due(
    options: BackupOptions, backups: list[BackupFile], last: Job | None, now: datetime
) -> bool:
    """Whether the schedule asks for a backup now."""
    if options.interval_hours <= 0:
        return False
    if last is not None and (last.status in ACTIVE or now - last.created_at < RETRY_AFTER):
        return False
    return not backups or now - backups[0].created >= timedelta(hours=options.interval_hours)


async def run_scheduler(state: AppState, check_seconds: float = CHECK_SECONDS) -> None:
    """Start a backup whenever it is due (at server start, then every ``check_seconds``)."""
    while True:
        try:
            options = state.settings.backup.options()
            database = database_of(state.database)
            backups = await asyncio.to_thread(list_backups, options.directory, database)
            if backup_due(options, backups, last_job(state), datetime.now(UTC)):
                log.info("scheduled backup into %s", options.directory)
                submit_backup(state)
        except Exception:
            log.exception("backup schedule check failed")
        await asyncio.sleep(check_seconds)


def _backup_out(backup: BackupFile) -> BackupFileOut:
    ok, note = restorable(backup.info)
    return BackupFileOut(
        name=backup.path.name,
        size=backup.size,
        created=backup.created,
        yamm_version=backup.info.yamm_version if backup.info else None,
        restorable=ok,
        restore_note=note,
        verified=backup.info.verified if backup.info else None,
        verified_at=(
            datetime.fromisoformat(backup.info.verified_at)
            if backup.info and backup.info.verified_at
            else None
        ),
    )


def _state_out(state: AppState) -> BackupStateOut:
    options = state.settings.backup.options()
    backups = list_backups(options.directory, database_of(state.database))
    last = last_job(state)
    verify = last_job(state, BACKUP_VERIFY)
    return BackupStateOut(
        options=BackupOptionsOut(
            directory=str(options.directory),
            keep=options.keep,
            interval_hours=options.interval_hours,
            embeddings=options.embeddings,
        ),
        backups=[_backup_out(b) for b in backups],
        job=job_out(last) if last else None,
        persisted=state.settings.backup.state_file is not None,
        verify_job=job_out(verify) if verify else None,
    )


@router.get("")
async def backup_state(state: StateDep) -> BackupStateOut:
    """Return the backup options, the existing backups and the latest backup job."""
    return await asyncio.to_thread(_state_out, state)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_backup(state: StateDep) -> JobOut:
    """Back up the database now."""
    return job_out(submit_backup(state))


@router.post("/verify", status_code=status.HTTP_202_ACCEPTED)
async def verify_backup(state: StateDep, name: str = Query(...)) -> JobOut:
    """Test-restore the backup ``name`` into a scratch database (the catalog stays as it is)."""
    database = database_of(state.database)
    match = ARCHIVE_RE.fullmatch(name)
    archive = state.settings.backup.options().directory / name
    if not match or match["database"] != database or not archive.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no backup {name!r} of this catalog")
    return job_out(submit_verify(state, archive))


def _writable_dir(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give an absolute folder")
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if not os.access(path, os.W_OK):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"not writable: {path}")
    return path


@router.put("/options")
async def save_options(body: BackupOptionsIn, state: StateDep) -> BackupStateOut:
    """Change folder, number kept, interval and embeddings (the folder is created)."""
    directory = await asyncio.to_thread(_writable_dir, body.directory)
    options = replace(
        state.settings.backup.options(),
        directory=directory,
        keep=body.keep,
        interval_hours=body.interval_hours,
        embeddings=body.embeddings,
    )
    await asyncio.to_thread(state.settings.backup.save_options, options)
    return await asyncio.to_thread(_state_out, state)


def _list_dirs(path: Path) -> BackupDirsOut:
    path = path.expanduser()
    if not path.is_absolute():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give an absolute folder")
    while not path.is_dir() and path != path.parent:
        path = path.parent  # a folder that does not exist yet: show its nearest parent
    try:
        dirs = sorted(
            (e.name for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")),
            key=str.casefold,
        )
    except OSError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    parent = None if path == path.parent else str(path.parent)
    return BackupDirsOut(path=str(path), parent=parent, dirs=dirs)


@router.get("/dirs")
async def backup_dirs(state: StateDep, path: str | None = Query(None)) -> BackupDirsOut:
    """List the sub-folders of ``path`` (default: the backup folder) to choose a target."""
    start = Path(path) if path else state.settings.backup.options().directory
    return await asyncio.to_thread(_list_dirs, start)
