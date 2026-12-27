"""Catalog management endpoints: imports, file check, metadata editing and export.

All long-running work runs as persisted background jobs on ``state.jobs`` (one after
another); :func:`resumers` tells the runner how to continue each kind after a restart.
"""

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response

from yamm.apps.name_tagger.names import NamesProgress, any_names, refresh
from yamm.apps.prompt_manager.importer import PromptImportProgress, import_prompts
from yamm.apps.thumbnail_viewer.darktable_import import DarktableImportProgress, run_import
from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    SessionDep,
    StateDep,
    UndoGroup,
    require_feature,
)
from yamm.apps.thumbnail_viewer.editing import ImageEdit, edit_images
from yamm.apps.thumbnail_viewer.exporting import XmpExportProgress, export_json, export_xmp
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.folder_import import FolderImportProgress, import_folder
from yamm.apps.thumbnail_viewer.maintenance import MaintenanceProgress, run_maintenance
from yamm.apps.thumbnail_viewer.models import TEXT_FIELDS
from yamm.apps.thumbnail_viewer.pairing import PairingError, detach_companions, join_pair
from yamm.apps.thumbnail_viewer.playback import VideoCheckProgress, any_undecided, plan_videos
from yamm.apps.thumbnail_viewer.removal import (
    FolderRemoveError,
    delete_images,
    plan_deletion,
    plan_folder_removal,
    remove_folder,
    remove_images,
    remove_missing,
)
from yamm.apps.thumbnail_viewer.schemas import (
    DeletePreviewOut,
    DeleteRequest,
    DeleteResultOut,
    DetachedOut,
    DetachResultOut,
    ExportRequest,
    FolderImportRequest,
    FolderRemoveOut,
    FolderRemoveRequest,
    ImageEditRequest,
    ImageIdsRequest,
    ImageMetaOut,
    JobOut,
    MaintenanceJobOut,
    MaintenanceRequest,
    PairJoinOut,
    PairJoinRequest,
    PromptImportRequest,
    RemoveResultOut,
    RestoreResultOut,
)
from yamm.apps.thumbnail_viewer.sizes import SizeProgress, any_unsized, measure_files
from yamm.apps.thumbnail_viewer.tagging import TaggingError
from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_thumbnails
from yamm.apps.thumbnail_viewer.undo import ACTION_EDIT, capture, record_changes
from yamm.apps.thumbnail_viewer.upscaled import restore_originals
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.jobs import CancelToken, Job, JobStatus, Resumer, Work
from yamm.shared.media import file_info
from yamm.shared.media_api import allowed_path

router = APIRouter(prefix="/api/catalog", tags=["catalog management"])

DARKTABLE_IMPORT = "darktable-import"
FOLDER_IMPORT = "folder-import"
MAINTENANCE = "maintenance"
NAMES = "names"
VIDEO_CHECK = "video-check"
SIZE_CHECK = "size-check"
PROMPT_IMPORT = "prompt-import"
XMP_EXPORT = "xmp-export"

MAINTENANCE_COUNTERS = (
    "total",
    "checked",
    "missing",
    "newly_missing",
    "found_again",
    "thumbnails_created",
    "thumbnail_errors",
    "truncated",
    "damage_changed",
    "thumbnails_removed",
    "dated",
    "variants_removed",
    "prompts_forgotten",
    "companions_dropped",
    "lenses_named",
    "located",
    "videos_checked",
    "posters_renewed",
    "seconds",
)


# Outputs are built from JSON snapshots: live jobs and jobs restored after a restart
# look the same.


def job_out(job: Job) -> JobOut:
    """Return the generic output of a catalog job."""
    progress, result = job.snapshot()
    return JobOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        params=job.params,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        progress=progress,
        result=result,
    )


def _maintenance_out(job: Job) -> MaintenanceJobOut:
    progress = job.snapshot()[0] or {}
    return MaintenanceJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        thumbnails=job.params["thumbnails"],
        **{k: progress.get(k, 0) for k in MAINTENANCE_COUNTERS},
    )


# --- work of each job kind (shared by submit and resume) --------------------------------


def _maintenance_work(
    state: AppState, thumbnails: bool, progress: MaintenanceProgress, cancel: CancelToken
) -> Work:
    settings = state.settings
    database = state.catalog.database  # the job belongs to the catalog it was queued in

    async def work() -> MaintenanceProgress:
        done = await run_maintenance(
            state.session_factory,
            settings.cache_dir,
            database,
            sizes=settings.pregen_sizes if thumbnails else (),
            workers=settings.maintenance_workers,
            progress=progress,
            cancel=cancel,
        )
        queue_analysis(state)
        if has_feature(state.catalog, Feature.NAME_TAGS):
            async with state.session_factory() as session:
                in_use = await any_names(session)
            if in_use:
                queue_names(state)
        return done

    return work


def queue_analysis(state: AppState) -> list[Job]:
    """Queue analysing new catalog images for the similar-image and the semantic search.

    Each analysis is queued when its ``AutoAnalyse`` is on and its extra (``ml``,
    ``clip``) is installed. They run on the duplicate finder's own queue, so imports and
    exports never wait for them.
    """
    jobs = []
    if state.settings.auto_analyse and state.duplicates.available:
        jobs.append(state.duplicates.submit_analysis())
    if state.settings.search.auto_analyse and state.search.available:
        jobs.append(state.search.submit_analysis())
    return jobs


def _names_work(state: AppState, progress: NamesProgress, cancel: CancelToken) -> Work:
    return lambda: refresh(state.session_factory, progress, cancel)


def queue_names(state: AppState) -> Job:
    """Queue looking for names in all paths and giving their tags (reusing a queued run).

    A run that has started already may have missed the latest change: it is not reused.
    """
    for job in state.jobs.list():
        if job.kind == NAMES and job.status is JobStatus.QUEUED:
            return job
    progress, token = NamesProgress(), CancelToken()
    return state.jobs.submit(
        NAMES, {}, _names_work(state, progress, token), progress=progress, cancel_token=token
    )


def _video_work(state: AppState, progress: VideoCheckProgress, cancel: CancelToken) -> Work:
    return lambda: plan_videos(
        state.session_factory, progress, cancel, workers=state.settings.maintenance_workers
    )


async def queue_video_check(state: AppState) -> Job | None:
    """Queue deciding which videos need a conversion, if that is open for any (else ``None``)."""
    if (job := state.pending(VIDEO_CHECK)) is not None:
        return job
    async with state.session_factory() as session:
        if not await any_undecided(session):
            return None
    progress, token = VideoCheckProgress(), CancelToken()
    return state.jobs.submit(
        VIDEO_CHECK, {}, _video_work(state, progress, token), progress=progress, cancel_token=token
    )


def _size_work(state: AppState, progress: SizeProgress, cancel: CancelToken) -> Work:
    return lambda: measure_files(state.session_factory, progress, cancel)


async def queue_size_check(state: AppState) -> Job | None:
    """Queue measuring the files without a stored size, if there are any (else ``None``)."""
    if (job := state.pending(SIZE_CHECK)) is not None:
        return job
    async with state.session_factory() as session:
        if not await any_unsized(session):
            return None
    progress, token = SizeProgress(), CancelToken()
    return state.jobs.submit(
        SIZE_CHECK, {}, _size_work(state, progress, token), progress=progress, cancel_token=token
    )


def _darktable_work(state: AppState, progress: DarktableImportProgress) -> Work:
    raw = has_feature(state.catalog, Feature.RAW)
    return lambda: run_import(state.settings.darktable, state.session_factory, progress, raw=raw)


def _folder_work(
    state: AppState, params: dict[str, Any], progress: FolderImportProgress, cancel: CancelToken
) -> Work:
    files = params.get("files")  # new images found by the folder watch
    return lambda: import_folder(
        state.session_factory,
        Path(params["folder"]),
        recursive=params["recursive"],
        files=[Path(f) for f in files] if files is not None else None,
        workers=state.settings.maintenance_workers,
        progress=progress,
        cancel=cancel,
        prompts=has_feature(state.catalog, Feature.PROMPTS),
        raw=has_feature(state.catalog, Feature.RAW),
    )


def queue_folder_import(
    state: AppState, folder: Path, recursive: bool = True, files: list[Path] | None = None
) -> Job:
    """Queue importing ``folder`` (only ``files`` if given), then a check + thumbnail run.

    An import of given ``files`` is one of the folder watch (``watch`` in its params).
    """
    params: dict[str, object] = {"folder": str(folder), "recursive": recursive}
    if files is not None:
        params |= {"files": [str(f) for f in files], "watch": True}
    progress, token = FolderImportProgress(), CancelToken()
    job = state.jobs.submit(
        FOLDER_IMPORT,
        params,
        _folder_work(state, params, progress, token),
        progress=progress,
        cancel_token=token,
    )
    queue_maintenance(state)
    return job


def _prompt_work(
    state: AppState, params: dict[str, Any], progress: PromptImportProgress, cancel: CancelToken
) -> Work:
    folder = params.get("folder")
    return lambda: import_prompts(
        state.session_factory,
        [Path(folder)] if folder else None,
        recursive=params.get("recursive", True),
        progress=progress,
        cancel=cancel,
    )


def queue_prompt_import(state: AppState, folder: Path | None = None, recursive: bool = True) -> Job:
    """Queue reading the prompt sidecars of ``folder`` (default: every catalog folder)."""
    params = {"folder": str(folder) if folder else None, "recursive": recursive}
    pending = state.pending(PROMPT_IMPORT)
    if pending is not None and pending.params == params:
        return pending
    progress, token = PromptImportProgress(), CancelToken()
    return state.jobs.submit(
        PROMPT_IMPORT,
        params,
        _prompt_work(state, params, progress, token),
        progress=progress,
        cancel_token=token,
    )


def _xmp_work(
    state: AppState, params: dict[str, Any], progress: XmpExportProgress, cancel: CancelToken
) -> Work:
    request = ExportRequest.model_validate(params)
    return lambda: export_xmp(
        state.session_factory,
        to_filter(request.filter) if request.filter else None,
        request.image_ids,
        workers=state.settings.maintenance_workers,
        progress=progress,
        cancel=cancel,
    )


def queue_maintenance(state: AppState, thumbnails: bool = True) -> Job:
    """Queue a check + thumbnail run (reusing a queued/running one)."""
    if (job := state.pending(MAINTENANCE)) is not None:
        return job
    progress, token = MaintenanceProgress(), CancelToken()
    return state.jobs.submit(
        MAINTENANCE,
        {"thumbnails": thumbnails},
        _maintenance_work(state, thumbnails, progress, token),
        progress=progress,
        cancel_token=token,
    )


def resumers(state: AppState) -> dict[str, Resumer]:
    """How to continue each catalog job kind after a restart.

    All of them simply start over with fresh progress, which is cheap and safe: imports
    skip known images and unchanged prompt files, the check skips existing thumbnails,
    the export rewrites the same sidecars. Jobs of the former ``darktable-sync`` are not resumed.
    """

    def token(job: Job) -> CancelToken:
        job.cancel_token = CancelToken()
        return job.cancel_token

    def darktable(job: Job) -> Work:
        job.progress = DarktableImportProgress()
        return _darktable_work(state, job.progress)

    def maintenance(job: Job) -> Work:
        job.progress = MaintenanceProgress()
        return _maintenance_work(state, job.params["thumbnails"], job.progress, token(job))

    def folder(job: Job) -> Work:
        job.progress = FolderImportProgress()
        return _folder_work(state, job.params, job.progress, token(job))

    def xmp(job: Job) -> Work:
        job.progress = XmpExportProgress()
        return _xmp_work(state, job.params, job.progress, token(job))

    def prompts(job: Job) -> Work:
        job.progress = PromptImportProgress()
        return _prompt_work(state, job.params, job.progress, token(job))

    def names(job: Job) -> Work:
        job.progress = NamesProgress()
        return _names_work(state, job.progress, token(job))

    def videos(job: Job) -> Work:
        job.progress = VideoCheckProgress()
        return _video_work(state, job.progress, token(job))

    def sizes(job: Job) -> Work:
        job.progress = SizeProgress()
        return _size_work(state, job.progress, token(job))

    return {
        NAMES: names,
        SIZE_CHECK: sizes,
        VIDEO_CHECK: videos,
        DARKTABLE_IMPORT: darktable,
        "darktable-sync": lambda job: None,
        MAINTENANCE: maintenance,
        FOLDER_IMPORT: folder,
        XMP_EXPORT: xmp,
        PROMPT_IMPORT: prompts,
    }


# --- endpoints ----------------------------------------------------------------------------


@router.post("/import/darktable", status_code=status.HTTP_202_ACCEPTED)
async def start_darktable_import(state: StateDep) -> JobOut:
    """Import new images of the Darktable library (one-time, additive, never overwrites).

    Reading the prompt sidecars of all catalog folders and a check + thumbnail run are
    queued right behind it.
    """
    if (job := state.pending(DARKTABLE_IMPORT)) is not None:
        return job_out(job)
    progress = DarktableImportProgress()
    job = state.jobs.submit(
        DARKTABLE_IMPORT,
        {"library": str(state.settings.darktable.library)},
        _darktable_work(state, progress),
        progress=progress,
    )
    if has_feature(state.catalog, Feature.PROMPTS):
        queue_prompt_import(state)
    queue_maintenance(state)
    return job_out(job)


@router.post("/import/folder", status_code=status.HTTP_202_ACCEPTED)
async def start_folder_import(body: FolderImportRequest, state: StateDep) -> JobOut:
    """Add the images of a folder below the media roots to the catalog."""
    folder = allowed_path(state.settings.media, body.folder)
    if not folder.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
    return job_out(queue_folder_import(state, folder, body.recursive))


@router.post(
    "/import/prompts",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_feature(Feature.PROMPTS))],
)
async def start_prompt_import(body: PromptImportRequest, state: StateDep) -> JobOut:
    """Read the prompt sidecars (``*.json`` next to the images) and link them.

    Without ``folder`` every catalog folder is read. Refused (403) in a catalog type
    without prompts.
    """
    folder = None
    if body.folder:
        folder = allowed_path(state.settings.media, body.folder)
        if not folder.is_dir():
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
    return job_out(queue_prompt_import(state, folder, body.recursive))


@router.get("/jobs")
async def list_jobs(state: StateDep, kind: str | None = None) -> list[JobOut]:
    """Return the catalog jobs (optionally of one ``kind``), newest first."""
    return [job_out(j) for j in state.jobs.list() if kind is None or j.kind == kind]


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, state: StateDep) -> JobOut:
    """Return one catalog job."""
    if (job := state.jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return job_out(job)


@router.post("/maintenance", status_code=status.HTTP_202_ACCEPTED)
async def start_maintenance(state: StateDep, body: MaintenanceRequest) -> MaintenanceJobOut:
    """Check all catalog files and pre-generate thumbnails in the background."""
    return _maintenance_out(queue_maintenance(state, body.thumbnails))


@router.get("/maintenance")
async def latest_maintenance(state: StateDep) -> MaintenanceJobOut | None:
    """Return the newest check job (``null`` if there is none)."""
    job = next((j for j in state.jobs.list() if j.kind == MAINTENANCE), None)
    return _maintenance_out(job) if job else None


@router.get("/maintenance/{job_id}")
async def maintenance_status(job_id: str, state: StateDep) -> MaintenanceJobOut:
    """Return one check job."""
    job = state.jobs.get(job_id)
    if job is None or job.kind != MAINTENANCE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _maintenance_out(job)


@router.patch("/images")
async def edit(
    body: ImageEditRequest, session: SessionDep, undo_group: UndoGroup = None
) -> dict[int, ImageMetaOut]:
    """Set rating / reject flag / text fields and add or remove color labels (undoable)."""
    edit_ = ImageEdit(
        rating=body.rating,
        rejected=body.rejected,
        add_labels=tuple(body.add_labels),
        remove_labels=tuple(body.remove_labels),
        texts={f: v for f in TEXT_FIELDS if (v := getattr(body, f)) is not None},
    )
    before = await capture(session, body.image_ids)
    try:
        changed = await edit_images(session, body.image_ids, edit_)
    except TaggingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    after = await capture(session, list(changed))
    await record_changes(session, ACTION_EDIT, before, after, undo_group)
    return {
        i: ImageMetaOut(
            rating=m.rating, rejected=m.rejected, color_labels=m.color_labels, **m.texts
        )
        for i, m in changed.items()
    }


@router.post("/images/remove")
async def remove(
    body: ImageIdsRequest, state: StateDep, session: SessionDep, undo_group: UndoGroup = None
) -> RemoveResultOut:
    """Remove images from the catalog; the files (and sidecars) stay where they are."""
    removed = await remove_images(session, body.image_ids, undo_group)
    await drop_thumbnails_of(state, body.image_ids)
    return RemoveResultOut(removed=len(removed.image_ids))


@router.post("/images/remove-missing")
async def remove_all_missing(
    state: StateDep, session: SessionDep, undo_group: UndoGroup = None
) -> RemoveResultOut:
    """Remove every image whose file is missing from the catalog (run the check first).

    Images in folders that cannot be reached count as missing too (see ``stats``).
    """
    removed = await remove_missing(session, undo_group)
    await drop_thumbnails_of(state, removed.image_ids)
    return RemoveResultOut(removed=len(removed.image_ids))


@router.post("/folder/remove/preview")
async def folder_remove_preview(body: FolderRemoveRequest, session: SessionDep) -> FolderRemoveOut:
    """Count the catalog images and watched folders removing the folder would take."""
    try:
        plan = await plan_folder_removal(session, body.folder)
    except FolderRemoveError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return FolderRemoveOut(folder=plan.folder, images=len(plan.image_ids), watches=plan.watches)


@router.post("/folder/remove")
async def folder_remove(
    body: FolderRemoveRequest, state: StateDep, session: SessionDep, undo_group: UndoGroup = None
) -> FolderRemoveOut:
    """Remove every catalog image below the folder (sub-folders included); files stay.

    The folder and the watched folders below it are no longer watched. The folder need
    not exist any more and works with file protection, since no file is touched.
    """
    try:
        done = await remove_folder(session, body.folder, undo_group)
    except FolderRemoveError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await drop_thumbnails_of(state, done.image_ids)
    return FolderRemoveOut(folder=done.folder, images=len(done.image_ids), watches=done.watches)


async def drop_thumbnails_of(state: AppState, image_ids: Sequence[int]) -> None:
    """Delete the thumbnails of images that left the catalog."""
    await asyncio.to_thread(
        drop_thumbnails, state.settings.cache_dir, state.catalog.database, image_ids
    )


def check_files_writable(state: AppState) -> None:
    """Refuse writing or moving image files in a catalog with file protection."""
    if state.catalog.protect_files:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"catalog {state.catalog.name!r} protects its files (no XMP export, no deleting); "
            "remove the images from the catalog instead",
        )


def writable_trash_dir(state: StateDep) -> Path:
    """Return the trash folder; refused in a catalog with file protection."""
    check_files_writable(state)
    return state.settings.trash_dir


@router.post("/images/delete/preview")
async def delete_preview(
    body: DeleteRequest, state: StateDep, session: SessionDep
) -> DeletePreviewOut:
    """List the files deleting the images would move (images, XMP and prompt JSON).

    ``originals`` counts upscaled images whose original exists (moved ``with_originals``).
    """
    check_files_writable(state)
    plan = await plan_deletion(session, body.image_ids, with_originals=body.with_originals)
    return DeletePreviewOut(
        images=len(plan.paths),
        files=[str(f) for f in plan.files],
        missing=[p for p, group in plan.groups.items() if Path(p) not in group],
        originals=plan.existing_originals,
    )


@router.post("/images/delete")
async def delete(body: DeleteRequest, state: StateDep, session: SessionDep) -> DeleteResultOut:
    """Move the image files with their XMP and prompt JSON sidecars into the trash folder.

    Images whose file cannot be moved stay in the catalog and are listed in ``failed``.
    The original of an upscaled image stays unless ``with_originals``.
    """
    check_files_writable(state)
    trash_dir = state.settings.trash_dir
    report = await delete_images(
        session, body.image_ids, trash_dir, with_originals=body.with_originals
    )
    await drop_thumbnails_of(state, report.image_ids)
    return DeleteResultOut(
        images=report.images,
        moved=report.moved,
        failed=report.failed,
        prompts=report.prompts,
        trash_dir=str(trash_dir),
    )


@router.post("/images/restore-original")
async def restore_original(
    body: ImageIdsRequest, state: StateDep, session: SessionDep
) -> RestoreResultOut:
    """Point upscaled images back to their original; the upscaled files go into the trash."""
    check_files_writable(state)
    report = await restore_originals(session, body.image_ids, state.settings.trash_dir)
    queue_analysis(state)  # embeddings of originals may be missing (analysed after the switch)
    return RestoreResultOut(restored=report.restored, moved=report.moved, failed=report.failed)


def _picture_size(path: Path) -> tuple[int | None, int | None]:
    try:
        info = file_info(path)
    except OSError:
        return None, None
    return info.width, info.height


@router.post("/images/detach-companion")
async def detach_companion(
    body: ImageIdsRequest, state: StateDep, session: SessionDep
) -> DetachResultOut:
    """Split RAW+JPEG pairs: each JPEG becomes an entry of its own ("Begleitbild lösen").

    The new entry copies rating, labels, texts and tags; no file is touched (also with
    file protection). Entries without a JPEG are skipped.
    """
    done = await detach_companions(session, body.image_ids, _picture_size)
    await drop_thumbnails_of(state, [d.raw_id for d in done])  # they showed the JPEG
    if done:
        queue_analysis(state)
    return DetachResultOut(detached=[DetachedOut(raw_id=d.raw_id, jpeg_id=d.jpeg_id) for d in done])


@router.post("/images/join-pair")
async def join_to_pair(body: PairJoinRequest, state: StateDep, session: SessionDep) -> PairJoinOut:
    """Join the entries of a RAW file and its JPEG (same folder and name) to one pair."""
    try:
        raw_id, dropped = await join_pair(session, *body.image_ids)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found") from exc
    except PairingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await drop_thumbnails_of(state, [raw_id, dropped])
    return PairJoinOut(image_id=raw_id, dropped_id=dropped)


def _check_export(body: ExportRequest) -> None:
    if not body.image_ids and body.filter is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give image_ids or a filter")


@router.post("/export/json")
async def export_as_json(body: ExportRequest, session: SessionDep) -> Response:
    """Download tags and metadata of the selected/filtered images as a JSON file."""
    _check_export(body)
    document = await export_json(
        session, to_filter(body.filter) if body.filter else None, body.image_ids
    )
    name = f"yamm-export-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    return Response(
        json.dumps(document, ensure_ascii=False, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/export/xmp", status_code=status.HTTP_202_ACCEPTED)
async def start_xmp_export(body: ExportRequest, state: StateDep) -> JobOut:
    """Write the XMP sidecars of the selected/filtered images in the background."""
    check_files_writable(state)
    _check_export(body)
    params = body.model_dump()
    progress, token = XmpExportProgress(), CancelToken()
    job = state.jobs.submit(
        XMP_EXPORT,
        params,
        _xmp_work(state, params, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return job_out(job)
