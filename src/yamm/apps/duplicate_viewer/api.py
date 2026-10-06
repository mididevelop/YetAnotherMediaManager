"""FastAPI application for the duplicate viewer.

Serves the JSON API under ``/api`` and, if built, the React UI from ``frontend/dist``.
The CNN is loaded lazily on the first scan, so the server starts without the ``ml`` extra.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_viewer.models import ImageEmbedding
from yamm.apps.duplicate_viewer.schemas import (
    CatalogFolderOut,
    CatalogScope,
    CatalogTagOut,
    JobOut,
    MatchOut,
    ScanRequest,
    ScanResultOut,
    StatsOut,
    TrashRequest,
    TrashResultOut,
)
from yamm.apps.duplicate_viewer.service import (
    DEFAULT_MAX_DISTANCE,
    delete_embeddings,
    find_duplicates_of,
    group_duplicates,
    scan_and_index,
    scan_files,
)
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    folder_counts,
    image_paths,
    mark_missing,
    tag_tree,
)
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.database import create_engine, create_session_factory, session_scope
from yamm.shared.job_store import SqlJobStore
from yamm.shared.jobs import Job, JobRunner, Work
from yamm.shared.links import AppLinkOut
from yamm.shared.logging import configure_logging
from yamm.shared.media import file_info, move_to_trash
from yamm.shared.media_api import FileOut, MediaSettings, allowed_path, create_media_router

if TYPE_CHECKING:
    from imagededup.methods import CNN

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"
#: seconds the catalog folder list (allowed file locations) is cached
MEDIA_TTL = 60.0

type CnnFactory = Callable[[], CNN]


def _default_cnn_factory() -> CNN:
    """Load the ResNet-50 extractor (requires ``uv sync --extra ml``)."""
    try:
        from yamm.apps.duplicate_viewer.features import create_cnn
    except ImportError as exc:
        raise RuntimeError("ML dependencies missing, run: uv sync --extra ml") from exc
    return create_cnn()


class AppState:
    """Long-lived objects shared by all requests."""

    def __init__(self, settings: DuplicateViewerSettings, cnn_factory: CnnFactory) -> None:
        """Create engine, session factory and job runner (no I/O happens here)."""
        self.settings = settings
        self.engine = create_engine(settings.database)
        self.session_factory = create_session_factory(self.engine)
        self.jobs = JobRunner(store=SqlJobStore(self.session_factory, "duplicate_viewer"))
        self._cnn_factory = cnn_factory
        self._cnn: CNN | None = None
        self._cnn_lock = asyncio.Lock()
        self._media: MediaSettings | None = None
        self._media_loaded = 0.0

    async def media(self) -> MediaSettings:
        """Return media settings whose files also include all catalog folders.

        The folder list is cached for :data:`MEDIA_TTL` seconds.
        """
        if self._media is None or time.monotonic() - self._media_loaded > MEDIA_TTL:
            async with self.session_factory() as session:
                folders = await session.scalars(select(CatalogImage.folder).distinct())
                dirs = frozenset(folders.all())
            self._media = replace(self.settings.media, file_dirs=dirs)
            self._media_loaded = time.monotonic()
        return self._media

    async def cnn(self) -> CNN:
        """Return the CNN, loading model weights on first use."""
        async with self._cnn_lock:
            if self._cnn is None:
                self._cnn = await asyncio.to_thread(self._cnn_factory)
            return self._cnn


def get_state(request: Request) -> AppState:
    """Return the application state."""
    return request.app.state.yamm


async def get_session(
    state: Annotated[AppState, Depends(get_state)],
) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped session that commits on success."""
    async for session in session_scope(state.session_factory):
        yield session


StateDep = Annotated[AppState, Depends(get_state)]
# scope="function": commit before the response is sent, so a client reading right
# after a change (e.g. a page reload) sees it
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def _allowed(state: AppState, raw: str, *, image: bool = False) -> Path:
    """Resolve a client-supplied path below the roots (images: or in a catalog folder)."""
    return allowed_path(await state.media(), raw, image=image)


async def get_media(state: Annotated[AppState, Depends(get_state)]) -> MediaSettings:
    """Return the media settings for the shared browse endpoints."""
    return await state.media()


def _job_out(job: Job) -> JobOut:
    return JobOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        params=job.params,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.error,
        result=job.snapshot()[1],  # live result or one restored from the database
    )


def _describe_scope(scope: CatalogScope) -> str:
    parts = [f"Katalog: {scope.folder or 'alle Ordner'}"]
    if scope.tags:
        parts.append(f"Tags: {(' + ' if scope.match_all else ' | ').join(scope.tags)}")
    return " · ".join(parts)


async def _run_scan(state: AppState, folder: Path | None, request: ScanRequest) -> ScanResultOut:
    """Background work of a scan job: encode, store, find and group duplicates."""
    cnn = await state.cnn()
    encoded = None
    async with state.session_factory() as session:
        if folder is not None:
            count, matches = await scan_and_index(
                session,
                cnn,
                folder,
                min_similarity=request.min_similarity,
                recursive=request.recursive,
            )
            label = str(folder)
        else:
            scope = request.catalog
            assert scope is not None
            files = await image_paths(
                session,
                ImageFilter(
                    tags=tuple(scope.tags),
                    match_all=scope.match_all,
                    folder=scope.folder,
                    recursive=scope.recursive,
                    include_rejected=True,
                ),
            )
            files = await asyncio.to_thread(lambda: [f for f in files if f.is_file()])
            count, encoded, matches = await scan_files(
                session, cnn, files, min_similarity=request.min_similarity
            )
            label = _describe_scope(scope)
        await session.commit()

    def describe() -> list[list[FileOut]]:
        groups = []
        for group in group_duplicates(matches):
            infos = sorted(
                (file_info(p) for p in group if p.is_file()),
                key=lambda i: (i.pixels, i.size),
                reverse=True,
            )
            if len(infos) > 1:
                groups.append([FileOut.of(i) for i in infos])
        return groups

    groups = await asyncio.to_thread(describe)
    return ScanResultOut(folder=label, image_count=count, groups=groups, encoded=encoded)


api = APIRouter(prefix="/api")


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@api.get("/links")
async def links(state: StateDep) -> dict[str, AppLinkOut]:
    """Return where the other YAMM apps are reachable (for links in the UI)."""
    return {"thumbnail_viewer": AppLinkOut.of(state.settings.thumbnail_viewer)}


@api.get("/stats")
async def stats(state: StateDep, session: SessionDep) -> StatsOut:
    """Return the number of stored embeddings and the configured roots."""
    count = await session.scalar(select(func.count()).select_from(ImageEmbedding))
    return StatsOut(embeddings=count or 0, roots=[str(r) for r in state.settings.roots])


@api.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def start_scan(body: ScanRequest, state: StateDep) -> JobOut:
    """Start a background scan of a folder or of catalog images (index + duplicate search)."""
    folder = None
    params = body.model_dump()
    if body.folder is not None:
        folder = await _allowed(state, body.folder)
        if not folder.is_dir():
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
        params["folder"] = str(folder)
    job = state.jobs.submit("scan", params, _scan_work(state, folder, body))
    return _job_out(job)


def _scan_work(state: AppState, folder: Path | None, request: ScanRequest) -> Work:
    return lambda: _run_scan(state, folder, request)


def _resume_scan(state: AppState, job: Job) -> Work:
    """Rerun an interrupted scan (stored embeddings of catalog files are reused)."""
    request = ScanRequest.model_validate(job.params)
    return _scan_work(state, Path(request.folder) if request.folder else None, request)


@api.get("/catalog/folders")
async def catalog_folders(session: SessionDep) -> list[CatalogFolderOut]:
    """Return the Darktable folders of the catalog (shared with the thumbnail viewer)."""
    folders = await folder_counts(session)
    return [CatalogFolderOut(folder=f.folder, images=f.images) for f in folders]


@api.get("/catalog/tags")
async def catalog_tags(session: SessionDep) -> list[CatalogTagOut]:
    """Return the catalog tags with image counts."""
    return [
        CatalogTagOut(path=t.path, name=t.name, depth=t.depth, total=t.total)
        for t in await tag_tree(session)
    ]


@api.get("/jobs")
async def list_jobs(state: StateDep) -> list[JobOut]:
    """Return all known jobs, newest first."""
    return [_job_out(j) for j in state.jobs.list()]


@api.get("/jobs/{job_id}")
async def get_job(job_id: str, state: StateDep) -> JobOut:
    """Return a single job including its result once finished."""
    if (job := state.jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _job_out(job)


@api.get("/duplicates")
async def duplicates(
    state: StateDep,
    session: SessionDep,
    path: str,
    max_distance: Annotated[float, Query(ge=0.0, le=2.0)] = DEFAULT_MAX_DISTANCE,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> list[MatchOut]:
    """Find stored images similar to an indexed one (SQL cosine distance)."""
    image = await _allowed(state, path, image=True)
    try:
        matches = await find_duplicates_of(session, image, max_distance=max_distance, limit=limit)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not indexed yet") from exc
    existing = [m for m in matches if m.file_path.is_file()]
    infos = await asyncio.to_thread(lambda: [file_info(m.file_path) for m in existing])
    return [
        MatchOut(file=FileOut.of(i), distance=m.distance)
        for i, m in zip(infos, existing, strict=True)
    ]


@api.post("/trash")
async def trash(body: TrashRequest, state: StateDep, session: SessionDep) -> TrashResultOut:
    """Move files into the trash folder and drop their embeddings."""
    moved: dict[str, str] = {}
    failed: dict[str, str] = {}
    for raw in body.paths:
        try:
            source = await _allowed(state, raw, image=True)
            target = await asyncio.to_thread(move_to_trash, source, state.settings.trash_dir)
        except (HTTPException, OSError) as exc:
            failed[raw] = exc.detail if isinstance(exc, HTTPException) else str(exc)
        else:
            moved[str(source)] = str(target)
    await delete_embeddings(session, [Path(p) for p in moved])
    # Darktable still knows these files: flag them, the catalog hides and lists them
    await mark_missing(session, moved)
    return TrashResultOut(moved=moved, failed=failed)


def create_app(
    settings: DuplicateViewerSettings | None = None,
    cnn_factory: CnnFactory = _default_cnn_factory,
) -> FastAPI:
    """Create the duplicate viewer app (API + built frontend, if present).

    Without ``settings`` the active config file is used, as by :func:`run`.
    """
    settings = settings or DuplicateViewerSettings.from_config(load_default_config())
    state = AppState(settings, cnn_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await state.jobs.restore({"scan": lambda job: _resume_scan(state, job)})
        yield
        await state.jobs.cancel_all()
        await state.engine.dispose()

    app = FastAPI(title="YAMM Duplicate Viewer", lifespan=lifespan)
    app.state.yamm = state
    app.include_router(api)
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
        filename="duplicate_viewer.log",
    )
    settings = DuplicateViewerSettings.from_config(config)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
