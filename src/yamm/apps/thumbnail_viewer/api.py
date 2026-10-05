"""FastAPI application for the thumbnail viewer.

* ``/api/dirs|images|thumbnail|image``: file system browsing below ``<Media> Root``
* ``/api/upscale``: queue catalog images or files for Upscayl (one image at a time)
* ``/api/catalog/...``: the Darktable catalog (search, tags, folders, sync) plus YAMM's
  own tags (create/rename/delete, assign/remove); catalog images are served by id, so
  their folders need not be configured as media roots
* ``/``: the built React UI (``frontend/dist``), if present
"""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    ImageTags,
    MissingMode,
    SortOrder,
    catalog_stats,
    folder_counts,
    get_image,
    search_images,
    tag_tree,
    tags_of_images,
)
from yamm.apps.thumbnail_viewer.maintenance import MaintenanceProgress, run_maintenance
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.schemas import (
    CatalogImageOut,
    CatalogStatsOut,
    FolderOut,
    ImagePageOut,
    ImageTagsOut,
    MaintenanceJobOut,
    MaintenanceRequest,
    SyncJobOut,
    TagCreate,
    TaggingRequest,
    TaggingResultOut,
    TagOut,
    TagRename,
    UpscaleItemOut,
    UpscaleJobOut,
    UpscaleOptionsOut,
    UpscaleOut,
    UpscaleRequest,
)
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.sync import run_sync
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    TagLockedError,
    TagNotFoundError,
    assign_tags,
    delete_tag,
    ensure_tags,
    rename_tag,
    unassign_tags,
)
from yamm.apps.upscaler.batch import (
    ItemStatus,
    UpscaleBatch,
    UpscaleItem,
    plan_batch,
    run_batch_async,
)
from yamm.apps.upscaler.commands import SCALES
from yamm.apps.upscaler.models import UpscaleResult
from yamm.apps.upscaler.runner import UpscaleError, resolve_binary
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.apps.upscaler.store import existing, record_upscales, upscales_of
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.database import create_engine, create_session_factory, session_scope
from yamm.shared.job_store import SqlJobStore
from yamm.shared.jobs import ACTIVE, Job, JobRunner, Work
from yamm.shared.logging import configure_logging
from yamm.shared.media_api import MediaSettings, allowed_path, create_media_router
from yamm.shared.thumbnails import get_thumbnail

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


class AppState:
    """Long-lived objects shared by all requests."""

    def __init__(self, settings: ThumbnailViewerSettings) -> None:
        """Create engine, session factory and job runner (no I/O happens here)."""
        self.settings = settings
        self.engine = create_engine(settings.database)
        self.session_factory = create_session_factory(self.engine)
        store = SqlJobStore(self.session_factory, "thumbnail_viewer")
        self.jobs = JobRunner(store=store)
        #: separate queue so a long upscale run never delays a Darktable sync
        self.upscale_jobs = JobRunner(store=store)


def get_state(request: Request) -> AppState:
    """Return the application state."""
    return request.app.state.yamm


def get_media(state: Annotated[AppState, Depends(get_state)]) -> MediaSettings:
    """Return the media settings for the shared browse endpoints."""
    return state.settings.media


async def get_session(
    state: Annotated[AppState, Depends(get_state)],
) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped session."""
    async for session in session_scope(state.session_factory):
        yield session


StateDep = Annotated[AppState, Depends(get_state)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]

api = APIRouter(prefix="/api")
catalog = APIRouter(prefix="/api/catalog", tags=["catalog"])


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


def _upscale_out(result: UpscaleResult) -> UpscaleOut:
    return UpscaleOut(
        id=result.id,
        name=Path(result.output_path).name,
        model=result.model,
        scale=result.scale,
        url=f"/api/upscale/results/{result.id}/file",
    )


async def _upscales_by_image(
    session: AsyncSession, images: list[CatalogImage]
) -> dict[int, list[UpscaleOut]]:
    """Return the existing upscaled versions of ``images`` by image id."""
    found = await upscales_of(session, [i.path for i in images])
    found = await asyncio.to_thread(existing, found)
    return {i.id: [_upscale_out(r) for r in found.get(i.path, [])] for i in images}


def _image_out(
    image: CatalogImage, tags: ImageTags, upscales: list[UpscaleOut] | None = None
) -> CatalogImageOut:
    return CatalogImageOut(
        id=image.id,
        path=image.path,
        filename=image.filename,
        folder=image.folder,
        width=image.width,
        height=image.height,
        taken_at=image.taken_at,
        rating=image.rating,
        rejected=image.rejected,
        color_labels=list(image.color_labels),
        tags=tags.all,
        user_tags=tags.user,
        upscales=upscales or [],
        missing=image.missing,
        source_path=image.source_path,
    )


@catalog.get("/images")
async def images(
    session: SessionDep,
    tags: Annotated[list[str], Query()] = [],  # noqa: B006 - FastAPI copies defaults
    match: Annotated[str, Query(pattern="^(all|any)$")] = "all",
    children: bool = True,
    min_rating: Annotated[int, Query(ge=0, le=5)] = 0,
    rejected: bool = False,
    colors: Annotated[list[int], Query()] = [],  # noqa: B006
    folder: str | None = None,
    recursive: bool = False,
    taken_from: datetime | None = None,
    taken_to: datetime | None = None,
    missing: MissingMode = MissingMode.HIDE,
    order: SortOrder = SortOrder.TAKEN_DESC,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ImagePageOut:
    """Search the catalog: several tags (AND/OR, incl. sub-tags) plus metadata filters."""
    image_filter = ImageFilter(
        tags=tuple(tags),
        match_all=match == "all",
        include_children=children,
        min_rating=min_rating,
        include_rejected=rejected,
        color_labels=tuple(colors),
        folder=folder,
        recursive=recursive,
        taken_from=taken_from,
        taken_to=taken_to,
        missing=missing,
    )
    result = await search_images(session, image_filter, order=order, limit=limit, offset=offset)
    upscales = await _upscales_by_image(session, result.images)
    return ImagePageOut(
        total=result.total,
        offset=offset,
        images=[
            _image_out(i, result.tags.get(i.id, ImageTags()), upscales[i.id]) for i in result.images
        ],
    )


async def _tree(session: AsyncSession) -> list[TagOut]:
    return [TagOut(**asdict(node)) for node in await tag_tree(session)]


@contextmanager
def _tagging_errors() -> Iterator[None]:
    """Translate tagging exceptions into HTTP errors."""
    try:
        yield
    except TagNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except TagLockedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except TaggingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@catalog.get("/tags")
async def tags(session: SessionDep) -> list[TagOut]:
    """Return the tag hierarchy with image counts."""
    return await _tree(session)


@catalog.post("/tags", status_code=status.HTTP_201_CREATED)
async def create_tag(body: TagCreate, session: SessionDep) -> list[TagOut]:
    """Create a YAMM tag (and missing parent levels); returns the updated tree."""
    with _tagging_errors():
        await ensure_tags(session, [body.path])
    return await _tree(session)


@catalog.patch("/tags/{tag_id}")
async def rename(tag_id: int, body: TagRename, session: SessionDep) -> list[TagOut]:
    """Rename a YAMM tag (409 if Darktable knows it or a sub-tag)."""
    with _tagging_errors():
        await rename_tag(session, tag_id, body.name)
    return await _tree(session)


@catalog.delete("/tags/{tag_id}")
async def remove_tag(tag_id: int, session: SessionDep) -> list[TagOut]:
    """Delete a YAMM tag with its sub-tags and assignments."""
    with _tagging_errors():
        await delete_tag(session, tag_id)
    return await _tree(session)


@catalog.post("/tagging")
async def tagging(body: TaggingRequest, session: SessionDep) -> TaggingResultOut:
    """Add and/or remove tags on several images at once (YAMM assignments only)."""
    with _tagging_errors():
        if body.add:
            await assign_tags(session, body.image_ids, body.add)
        if body.remove:
            await unassign_tags(session, body.image_ids, body.remove)
        if not body.add and not body.remove:
            raise TaggingError("nothing to add or remove")
    current = await tags_of_images(session, body.image_ids)
    return TaggingResultOut(
        images={
            i: ImageTagsOut(tags=t.all, user_tags=t.user)
            for i in body.image_ids
            for t in [current.get(i, ImageTags())]
        },
        tags=await _tree(session),
    )


@catalog.get("/folders")
async def folders(session: SessionDep) -> list[FolderOut]:
    """Return the Darktable folders with image counts."""
    return [FolderOut(**asdict(f)) for f in await folder_counts(session)]


@catalog.get("/stats")
async def stats(state: StateDep, session: SessionDep) -> CatalogStatsOut:
    """Return catalog size and the time of the last sync."""
    s = await catalog_stats(session)
    return CatalogStatsOut(
        images=s.images,
        tags=s.tags,
        last_synced=s.last_synced,
        darktable_library=str(state.settings.darktable.library),
        missing=s.missing,
    )


@catalog.get("/missing.txt", response_class=PlainTextResponse)
async def missing_list(session: SessionDep) -> str:
    """List the Darktable paths of missing images, one per line (to remove them there)."""
    rows = await session.scalars(
        select(CatalogImage.source_path)
        .where(CatalogImage.missing.is_(True))
        .distinct()
        .order_by(CatalogImage.source_path)
    )
    return "".join(f"{path}\n" for path in rows)


async def _catalog_file(session: AsyncSession, image_id: int) -> Path:
    """Return the file of a catalog image or raise 404."""
    image = await get_image(session, image_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
    path = Path(image.path)
    if not await asyncio.to_thread(path.is_file):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"file missing: {path}")
    return path


@catalog.get("/images/{image_id}/thumbnail")
async def catalog_thumbnail(
    image_id: int,
    state: StateDep,
    session: SessionDep,
    size: Annotated[int, Query(ge=32, le=1024)] = 256,
) -> FileResponse:
    """Return a cached WEBP thumbnail of a catalog image."""
    path = await _catalog_file(session, image_id)
    try:
        thumb = await asyncio.to_thread(get_thumbnail, path, state.settings.cache_dir, (size, size))
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    return FileResponse(thumb, media_type="image/webp", headers={"Cache-Control": "max-age=86400"})


@catalog.get("/images/{image_id}/file")
async def catalog_file(image_id: int, session: SessionDep) -> FileResponse:
    """Return the original file of a catalog image."""
    return FileResponse(await _catalog_file(session, image_id))


# Job outputs are built from JSON snapshots, so live jobs and jobs restored from the
# database after a restart look the same.


def _job_out(job: Job) -> SyncJobOut:
    return SyncJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        created_at=job.created_at,
        finished_at=job.finished_at,
        result=job.snapshot()[1],
    )


MAINTENANCE_COUNTERS = (
    "total",
    "checked",
    "missing",
    "newly_missing",
    "found_again",
    "thumbnails_created",
    "thumbnail_errors",
    "seconds",
)


def _pending(state: AppState, kind: str) -> Job | None:
    return next((j for j in state.jobs.list() if j.kind == kind and j.status in ACTIVE), None)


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


def _maintenance_work(state: AppState, thumbnails: bool, progress: MaintenanceProgress) -> Work:
    settings = state.settings
    return lambda: run_maintenance(
        state.session_factory,
        settings.cache_dir,
        sizes=settings.pregen_sizes if thumbnails else (),
        workers=settings.maintenance_workers,
        progress=progress,
    )


def _sync_work(state: AppState) -> Work:
    return lambda: run_sync(state.settings.darktable, state.session_factory)


def _queue_maintenance(state: AppState, thumbnails: bool = True) -> Job:
    """Queue a maintenance run (reusing a queued/running one)."""
    if (job := _pending(state, "maintenance")) is not None:
        return job
    progress = MaintenanceProgress()
    return state.jobs.submit(
        "maintenance",
        {"thumbnails": thumbnails},
        _maintenance_work(state, thumbnails, progress),
        progress=progress,
    )


def _resume_maintenance(state: AppState, job: Job) -> Work:
    """Restart an interrupted check from scratch (existing thumbnails are skipped)."""
    job.progress = MaintenanceProgress()
    return _maintenance_work(state, job.params["thumbnails"], job.progress)


@catalog.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def start_sync(state: StateDep) -> SyncJobOut:
    """Start a background sync from Darktable (reuses a sync that is already pending).

    A maintenance run (file check + thumbnails) is queued right behind it.
    """
    if (job := _pending(state, "darktable-sync")) is not None:
        return _job_out(job)
    job = state.jobs.submit(
        "darktable-sync", {"library": str(state.settings.darktable.library)}, _sync_work(state)
    )
    _queue_maintenance(state)
    return _job_out(job)


@catalog.post("/maintenance", status_code=status.HTTP_202_ACCEPTED)
async def start_maintenance(state: StateDep, body: MaintenanceRequest) -> MaintenanceJobOut:
    """Check all catalog files and pre-generate thumbnails in the background."""
    return _maintenance_out(_queue_maintenance(state, body.thumbnails))


@catalog.get("/maintenance")
async def latest_maintenance(state: StateDep) -> MaintenanceJobOut | None:
    """Return the newest maintenance job (``null`` if none ran since the server start)."""
    job = next((j for j in state.jobs.list() if j.kind == "maintenance"), None)
    return _maintenance_out(job) if job else None


@catalog.get("/maintenance/{job_id}")
async def maintenance_status(job_id: str, state: StateDep) -> MaintenanceJobOut:
    """Return one maintenance job."""
    job = state.jobs.get(job_id)
    if job is None or job.kind != "maintenance":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _maintenance_out(job)


@catalog.get("/sync/{job_id}")
async def sync_status(job_id: str, state: StateDep) -> SyncJobOut:
    """Return the state of a sync job."""
    if (job := state.jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _job_out(job)


upscale = APIRouter(prefix="/api/upscale", tags=["upscale"])


def _upscale_options(settings: UpscalerSettings) -> UpscaleOptionsOut:
    """Check binary and model (blocking: touches the file system)."""
    defaults = settings.defaults
    models = settings.models()
    reason = None
    try:
        resolve_binary(defaults.binary)
    except UpscaleError as exc:
        reason = str(exc)
    if reason is None and models and defaults.model not in models:
        reason = f"model {defaults.model!r} not found in {defaults.models_dir}"
    return UpscaleOptionsOut(
        available=reason is None,
        reason=reason,
        models=models or [defaults.model],
        model=defaults.model,
        scale=defaults.scale,
        scales=sorted(SCALES),
        output_dir=str(settings.output_dir),
    )


def _upscale_job_out(job: Job) -> UpscaleJobOut:
    items = (job.snapshot()[0] or {}).get("items", [])
    counts = Counter(item["status"] for item in items)
    current = next((i for i in items if i["status"] == ItemStatus.RUNNING), None)
    return UpscaleJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        model=job.params["model"],
        scale=job.params["scale"],
        output_dir=job.params["output_dir"],
        total=len(items),
        finished=sum(counts[s] for s in FINISHED_ITEMS),
        done=counts[ItemStatus.DONE],
        skipped=counts[ItemStatus.SKIPPED],
        failed=counts[ItemStatus.FAILED],
        current=current["command"]["input_path"] if current else None,
        items=[
            UpscaleItemOut(
                input=item["command"]["input_path"],
                output=item["command"]["output_path"],
                status=item["status"],
                error=item["error"],
                seconds=item["seconds"],
            )
            for item in items
        ],
    )


FINISHED_ITEMS = (ItemStatus.DONE, ItemStatus.SKIPPED, ItemStatus.FAILED)


def _upscale_work(state: AppState, batch: UpscaleBatch) -> Work:
    """Run ``batch`` and record every finished image (marks/links in the catalog)."""

    async def record(item: UpscaleItem) -> None:
        if item.status is ItemStatus.DONE:
            async with state.session_factory() as s, s.begin():
                await record_upscales(s, [item])

    return lambda: run_batch_async(batch, state.settings.upscaler.timeout, on_item=record)


def _resume_upscale(state: AppState, job: Job) -> Work:
    """Continue an interrupted batch: only images that were not finished run again."""
    settings = state.settings.upscaler
    items = []
    for stored in (job.progress or {}).get("items", []):
        cmd = stored["command"]
        status_ = ItemStatus(stored["status"])
        items.append(
            UpscaleItem(
                settings.command(
                    Path(cmd["input_path"]),
                    Path(cmd["output_path"]),
                    model=cmd["model"],
                    scale=cmd["scale"],
                    output_format=cmd["output_format"],
                ),
                status=ItemStatus.PENDING if status_ is ItemStatus.RUNNING else status_,
                error=stored["error"],
                seconds=stored["seconds"],
            )
        )
    job.progress = UpscaleBatch(items)
    return _upscale_work(state, job.progress)


async def _upscale_inputs(
    state: AppState, session: AsyncSession, body: UpscaleRequest
) -> list[Path]:
    """Resolve catalog ids and media paths to files (404/403 for unknown or foreign ones)."""
    inputs: list[Path] = []
    if body.image_ids:
        rows = await session.execute(
            select(CatalogImage.id, CatalogImage.path).where(CatalogImage.id.in_(body.image_ids))
        )
        by_id = {image_id: Path(path) for image_id, path in rows}
        if missing := sorted(set(body.image_ids) - set(by_id)):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown images: {missing}")
        inputs += [by_id[i] for i in body.image_ids]
    media = state.settings.media
    inputs += [allowed_path(media, raw, image=True) for raw in body.paths]
    if not inputs:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no images given")
    return inputs


@upscale.get("/options")
async def upscale_options(state: StateDep) -> UpscaleOptionsOut:
    """Return models, defaults and whether Upscayl can run at all."""
    return await asyncio.to_thread(_upscale_options, state.settings.upscaler)


@upscale.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_upscale(
    body: UpscaleRequest, state: StateDep, session: SessionDep
) -> UpscaleJobOut:
    """Queue images for upscaling; jobs run one after another, one image at a time."""
    settings = state.settings.upscaler
    inputs = await _upscale_inputs(state, session, body)
    overrides = {k: v for k, v in (("model", body.model), ("scale", body.scale)) if v is not None}
    if body.model is not None:
        models = await asyncio.to_thread(settings.models)
        if models and body.model not in models:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown model {body.model!r}"
            )
    try:
        batch = await asyncio.to_thread(
            lambda: plan_batch(inputs, settings, overwrite=body.overwrite, **overrides)
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    template = batch.items[0].command
    job = state.upscale_jobs.submit(
        "upscale",
        {
            "images": len(batch.items),
            "model": template.model,
            "scale": template.scale,
            "output_dir": str(template.output_path.parent),
        },
        _upscale_work(state, batch),
        progress=batch,
    )
    return _upscale_job_out(job)


@upscale.get("")
async def upscale_jobs(state: StateDep) -> list[UpscaleJobOut]:
    """Return known upscale jobs, newest first."""
    return [_upscale_job_out(job) for job in state.upscale_jobs.list()]


@upscale.get("/images")
async def upscales_of_images(
    session: SessionDep,
    ids: Annotated[list[int], Query(max_length=1000)] = [],  # noqa: B006
) -> dict[int, list[UpscaleOut]]:
    """Return the upscaled versions of catalog images (to refresh marks after a job)."""
    images = list(
        (await session.scalars(select(CatalogImage).where(CatalogImage.id.in_(ids)))).all()
    )
    return await _upscales_by_image(session, images)


@upscale.get("/results/{result_id}/file")
async def upscale_file(result_id: int, session: SessionDep) -> FileResponse:
    """Return an upscaled image (wherever it was written, e.g. by ``yamm-upscale -o``)."""
    result = await session.get(UpscaleResult, result_id)
    if result is None or not await asyncio.to_thread(Path(result.output_path).is_file):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "upscaled file not found")
    return FileResponse(result.output_path)


@upscale.get("/{job_id}")
async def upscale_job(job_id: str, state: StateDep) -> UpscaleJobOut:
    """Return one upscale job with per-file progress."""
    if (job := state.upscale_jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _upscale_job_out(job)


def create_app(settings: ThumbnailViewerSettings | None = None) -> FastAPI:
    """Create the thumbnail viewer app (API + built frontend, if present)."""
    state = AppState(settings or ThumbnailViewerSettings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # jobs interrupted by the last shutdown continue where possible
        await state.jobs.restore(
            {
                "darktable-sync": lambda job: _sync_work(state),
                "maintenance": lambda job: _resume_maintenance(state, job),
            }
        )
        await state.upscale_jobs.restore({"upscale": lambda job: _resume_upscale(state, job)})
        yield
        await state.jobs.cancel_all()
        await state.upscale_jobs.cancel_all()
        await state.engine.dispose()

    app = FastAPI(title="YAMM Thumbnail Viewer", lifespan=lifespan)
    app.state.yamm = state
    app.include_router(api)
    app.include_router(catalog)
    app.include_router(upscale)
    app.include_router(create_media_router(get_media), prefix="/api")
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


def run() -> None:
    """Start the server with settings from ``config/yamm.conf`` (or ``$YAMM_CONFIG``)."""
    import uvicorn

    config = load_default_config()
    log_dir = config.get("LogDir")
    configure_logging(
        config.get("LogLevel", "INFO"),
        resolve_path(config, log_dir) if log_dir else None,
        filename="thumbnail_viewer.log",
    )
    settings = ThumbnailViewerSettings.from_config(config)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
