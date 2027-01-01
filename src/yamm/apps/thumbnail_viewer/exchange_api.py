"""Exchange archives of catalog images (``/api/exchange``, ``specs/austausch.md``).

``POST /export`` packs the selected or filtered images with their sidecars as a catalog
job (``zip-export``); the finished zip is downloaded from ``/export/{job}/file``.
``POST /uploads`` takes an archive (the request body is the zip, so large archives never
sit in memory) and tells what it holds; ``POST /import`` unpacks it below a folder and
takes it into the catalog as a catalog job (``zip-import``). Archives and uploads live in
``<CacheDir>/exchange`` and are deleted after a day.
"""

import asyncio
import re
import uuid
from pathlib import Path
from typing import Annotated, Any, Final

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.exchange import (
    ExchangeError,
    ExportProgress,
    ImportProgress,
    archive_name,
    import_archive,
    plan_export,
    prune_old,
    summarise,
    write_archive,
)
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.manage_api import (
    job_out,
    queue_analysis,
    queue_maintenance,
)
from yamm.apps.thumbnail_viewer.schemas import ExportRequest, JobOut
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.file_response import AbortableFileResponse
from yamm.shared.jobs import CancelToken, Job, JobStatus, Resumer, Work
from yamm.shared.media_api import allowed_path

router = APIRouter(prefix="/api/exchange", tags=["exchange"])

ZIP_EXPORT: Final = "zip-export"
ZIP_IMPORT: Final = "zip-import"
#: archives and uploads are deleted after this many seconds
KEEP_SECONDS: Final = 24 * 3600
_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")


class ZipExportRequest(ExportRequest):
    """Images to pack: ids or a filter, and whether originals of upscaled images go along."""

    originals: bool = False


class UploadOut(BaseModel):
    """An uploaded exchange archive and what it holds."""

    upload: str
    name: str
    images: int
    bytes: int
    catalog: str | None
    exported_at: str | None
    yamm_version: str | None


class ZipImportRequest(BaseModel):
    """Where an uploaded archive goes."""

    upload: Annotated[str, Field(pattern=_UPLOAD_ID.pattern)]
    #: the folder (below the media roots) the archive is unpacked into
    folder: str
    #: a sub-folder of ``folder`` to unpack into (created; empty: ``folder`` itself)
    subfolder: Annotated[str | None, Field(max_length=255)] = None


def exchange_dir(state: AppState) -> Path:
    """Return the folder of finished exports."""
    return state.settings.cache_dir / "exchange"


def uploads_dir(state: AppState) -> Path:
    """Return the folder of uploaded archives."""
    return exchange_dir(state) / "uploads"


def _upload_path(state: AppState, upload: str) -> Path:
    if not _UPLOAD_ID.match(upload):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown upload")
    return uploads_dir(state) / f"{upload}.zip"


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


# --- export --------------------------------------------------------------------------------


def _export_work(
    state: AppState, params: dict[str, Any], progress: ExportProgress, cancel: CancelToken
) -> Work:
    request = ZipExportRequest.model_validate(params)
    folder = exchange_dir(state)
    catalog = state.catalog.name

    async def work() -> ExportProgress:
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(prune_old, folder, KEEP_SECONDS)
        async with state.session_factory() as session:
            items, missing = await plan_export(
                session,
                to_filter(request.filter) if request.filter else None,
                request.image_ids,
                originals=request.originals,
            )
        progress.skipped_missing = missing
        if not items:
            raise ExchangeError("Keine der Dateien ist vorhanden")
        target = folder / archive_name(catalog)
        return await asyncio.to_thread(
            write_archive, items, target, catalog=catalog, progress=progress, check=cancel.check
        )

    return work


@router.post("/export", status_code=status.HTTP_202_ACCEPTED)
async def start_export(body: ZipExportRequest, state: StateDep) -> JobOut:
    """Pack the selected/filtered images with their sidecars into a zip (catalog job)."""
    if not body.image_ids and body.filter is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give image_ids or a filter")
    params = body.model_dump()
    progress, token = ExportProgress(), CancelToken()
    job = state.jobs.submit(
        ZIP_EXPORT,
        params,
        _export_work(state, params, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return job_out(job)


def _job(state: AppState, job_id: str, kind: str) -> Job:
    job = state.jobs.get(job_id)
    if job is None or job.kind != kind:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return job


@router.get("/export/{job_id}/file")
async def export_file(job_id: str, state: StateDep) -> AbortableFileResponse:
    """Download the zip of a finished export."""
    job = _job(state, job_id, ZIP_EXPORT)
    result = job.snapshot()[1] if job.status is JobStatus.DONE else None
    name = result.get("archive") if isinstance(result, dict) else None
    path = exchange_dir(state) / name if isinstance(name, str) else None
    if path is None or path.name != name or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the archive is gone")
    return AbortableFileResponse(path, media_type="application/zip", filename=name)


# --- import --------------------------------------------------------------------------------


@router.post("/uploads", status_code=status.HTTP_201_CREATED)
async def upload(
    request: Request, state: StateDep, name: Annotated[str, Query(max_length=255)] = "archiv.zip"
) -> UploadOut:
    """Store an exchange archive sent as the request body; tell what it holds."""
    folder = uploads_dir(state)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(prune_old, folder, KEEP_SECONDS)
    upload_id = uuid.uuid4().hex
    path = folder / f"{upload_id}.zip"
    part = path.with_suffix(".part")
    try:
        with part.open("wb") as target:  # noqa: ASYNC230 - small writes between awaits
            async for chunk in request.stream():
                await asyncio.to_thread(target.write, chunk)
        await asyncio.to_thread(part.replace, path)
        summary = await asyncio.to_thread(summarise, path)
    except ExchangeError as exc:
        path.unlink(missing_ok=True)
        raise _unprocessable(exc) from exc
    finally:
        part.unlink(missing_ok=True)
    return UploadOut(
        upload=upload_id,
        name=Path(name).name,
        images=summary.images,
        bytes=summary.bytes,
        catalog=summary.catalog,
        exported_at=summary.exported_at,
        yamm_version=summary.yamm_version,
    )


def _import_work(
    state: AppState, params: dict[str, Any], progress: ImportProgress, cancel: CancelToken
) -> Work:
    archive, target = Path(params["archive"]), Path(params["target"])

    async def work() -> ImportProgress:
        done = await import_archive(
            state.session_factory,
            archive,
            target,
            prompts=has_feature(state.catalog, Feature.PROMPTS),
            raw=has_feature(state.catalog, Feature.RAW),
            workers=state.settings.maintenance_workers,
            progress=progress,
            cancel=cancel,
        )
        await asyncio.to_thread(archive.unlink, missing_ok=True)
        queue_analysis(state)
        return done

    return work


def _target(state: AppState, body: ZipImportRequest) -> Path:
    """Return the folder to unpack into, refusing places outside the media roots."""
    folder = allowed_path(state.settings.media, body.folder)
    if not folder.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
    trash = state.settings.trash_dir.expanduser().resolve()
    if folder.is_relative_to(trash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not into the trash folder")
    name = (body.subfolder or "").strip()
    if not name:
        return folder
    if name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"no valid name: {name!r}")
    return folder / name


@router.post("/import", status_code=status.HTTP_202_ACCEPTED)
async def start_import(body: ZipImportRequest, state: StateDep) -> JobOut:
    """Unpack an uploaded archive below a folder and take it into the catalog (catalog job).

    A check + thumbnail run is queued right behind it, as after a folder import.
    """
    archive = _upload_path(state, body.upload)
    if not archive.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the upload is gone, upload again")
    target = _target(state, body)
    params = {"archive": str(archive), "target": str(target), "upload": body.upload}
    progress, token = ImportProgress(), CancelToken()
    job = state.jobs.submit(
        ZIP_IMPORT,
        params,
        _import_work(state, params, progress, token),
        progress=progress,
        cancel_token=token,
    )
    queue_maintenance(state)
    return job_out(job)


def resumers(state: AppState) -> dict[str, Resumer]:
    """Start an interrupted import over (files already unpacked are used as they are).

    An interrupted export fails; the user exports again.
    """

    def zip_import(job: Job) -> Work | None:
        if not Path(job.params["archive"]).is_file():
            return None
        job.progress, job.cancel_token = ImportProgress(), CancelToken()
        return _import_work(state, job.params, job.progress, job.cancel_token)

    return {ZIP_EXPORT: lambda job: None, ZIP_IMPORT: zip_import}
