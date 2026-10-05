"""FastAPI application for the thumbnail viewer.

* ``/api/dirs|images|thumbnail|image``: file system browsing below ``<Media> Root``
* ``/api/catalog/...``: the Darktable catalog (search, tags, folders, sync); catalog
  images are served by id, so their folders need not be configured as media roots
* ``/``: the built React UI (``frontend/dist``), if present
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    SortOrder,
    catalog_stats,
    folder_counts,
    get_image,
    search_images,
    tag_tree,
)
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.schemas import (
    CatalogImageOut,
    CatalogStatsOut,
    FolderOut,
    ImagePageOut,
    SyncJobOut,
    TagOut,
)
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.sync import run_sync
from yamm.shared.config import load_default_config
from yamm.shared.database import create_engine, create_session_factory, session_scope
from yamm.shared.jobs import Job, JobRunner, JobStatus
from yamm.shared.logging import configure_logging
from yamm.shared.media_api import MediaSettings, create_media_router
from yamm.shared.thumbnails import get_thumbnail

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


class AppState:
    """Long-lived objects shared by all requests."""

    def __init__(self, settings: ThumbnailViewerSettings) -> None:
        """Create engine, session factory and job runner (no I/O happens here)."""
        self.settings = settings
        self.engine = create_engine(settings.database)
        self.session_factory = create_session_factory(self.engine)
        self.jobs = JobRunner()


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


def _image_out(image: CatalogImage, tags: list[str]) -> CatalogImageOut:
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
        tags=tags,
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
    )
    result = await search_images(session, image_filter, order=order, limit=limit, offset=offset)
    return ImagePageOut(
        total=result.total,
        offset=offset,
        images=[_image_out(i, result.tags.get(i.id, [])) for i in result.images],
    )


@catalog.get("/tags")
async def tags(session: SessionDep) -> list[TagOut]:
    """Return the tag hierarchy with image counts."""
    return [TagOut(**asdict(node)) for node in await tag_tree(session)]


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
    )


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


def _job_out(job: Job) -> SyncJobOut:
    return SyncJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        created_at=job.created_at,
        finished_at=job.finished_at,
        result=asdict(job.result) if job.result is not None else None,
    )


@catalog.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def start_sync(state: StateDep) -> SyncJobOut:
    """Start a background sync from Darktable (reuses a sync that is already pending)."""
    for job in state.jobs.list():
        if job.kind == "darktable-sync" and job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
            return _job_out(job)
    job = state.jobs.submit(
        "darktable-sync",
        {"library": str(state.settings.darktable.library)},
        lambda: run_sync(state.settings.darktable, state.session_factory),
    )
    return _job_out(job)


@catalog.get("/sync/{job_id}")
async def sync_status(job_id: str, state: StateDep) -> SyncJobOut:
    """Return the state of a sync job."""
    if (job := state.jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _job_out(job)


def create_app(settings: ThumbnailViewerSettings | None = None) -> FastAPI:
    """Create the thumbnail viewer app (API + built frontend, if present)."""
    state = AppState(settings or ThumbnailViewerSettings())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await state.jobs.cancel_all()
        await state.engine.dispose()

    app = FastAPI(title="YAMM Thumbnail Viewer", lifespan=lifespan)
    app.state.yamm = state
    app.include_router(api)
    app.include_router(catalog)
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
        Path(log_dir) if log_dir else None,
        filename="thumbnail_viewer.log",
    )
    settings = ThumbnailViewerSettings.from_config(config)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
