"""FastAPI application for the duplicate viewer.

Serves the JSON API under ``/api`` and, if built, the React UI from ``frontend/dist``.
The CNN is loaded lazily on the first scan, so the server starts without the ``ml`` extra.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_viewer.models import ImageEmbedding
from yamm.apps.duplicate_viewer.schemas import (
    FileOut,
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
)
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.shared.config import load_default_config
from yamm.shared.database import create_engine, create_session_factory, session_scope
from yamm.shared.jobs import Job, JobRunner
from yamm.shared.logging import configure_logging
from yamm.shared.media import (
    PathNotAllowedError,
    file_info,
    move_to_trash,
    resolve_allowed,
    resolve_image,
)
from yamm.shared.thumbnails import get_thumbnail

if TYPE_CHECKING:
    from imagededup.methods import CNN

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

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
        self.jobs = JobRunner()
        self._cnn_factory = cnn_factory
        self._cnn: CNN | None = None
        self._cnn_lock = asyncio.Lock()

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
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _allowed(state: AppState, raw: str, *, image: bool = False) -> Path:
    """Resolve a client-supplied path or raise the matching HTTP error."""
    try:
        if image:
            return resolve_image(raw, state.settings.roots)
        return resolve_allowed(raw, state.settings.roots)
    except PathNotAllowedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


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
        result=job.result,
    )


async def _run_scan(state: AppState, folder: Path, request: ScanRequest) -> ScanResultOut:
    """Background work of a scan job: encode, store, find and group duplicates."""
    cnn = await state.cnn()
    async with state.session_factory() as session, session.begin():
        count, matches = await scan_and_index(
            session,
            cnn,
            folder,
            min_similarity=request.min_similarity,
            recursive=request.recursive,
        )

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
    return ScanResultOut(folder=str(folder), image_count=count, groups=groups)


api = APIRouter(prefix="/api")


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@api.get("/stats")
async def stats(state: StateDep, session: SessionDep) -> StatsOut:
    """Return the number of stored embeddings and the configured roots."""
    count = await session.scalar(select(func.count()).select_from(ImageEmbedding))
    return StatsOut(embeddings=count or 0, roots=[str(r) for r in state.settings.roots])


@api.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def start_scan(body: ScanRequest, state: StateDep) -> JobOut:
    """Start a background scan (index + batch duplicate search) of a folder."""
    folder = _allowed(state, body.folder)
    if not folder.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
    params = body.model_dump() | {"folder": str(folder)}
    job = state.jobs.submit("scan", params, lambda: _run_scan(state, folder, body))
    return _job_out(job)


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
    image = _allowed(state, path)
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


@api.get("/thumbnail")
def thumbnail(
    state: StateDep, path: str, size: Annotated[int, Query(ge=32, le=1024)] = 256
) -> FileResponse:
    """Return a cached WEBP thumbnail (sync: runs in FastAPI's thread pool)."""
    image = _allowed(state, path, image=True)
    try:
        thumb = get_thumbnail(image, state.settings.cache_dir, (size, size))
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    return FileResponse(thumb, media_type="image/webp", headers={"Cache-Control": "max-age=86400"})


@api.get("/image")
def image(state: StateDep, path: str) -> FileResponse:
    """Return the original image file."""
    return FileResponse(_allowed(state, path, image=True))


@api.post("/trash")
async def trash(body: TrashRequest, state: StateDep, session: SessionDep) -> TrashResultOut:
    """Move files into the trash folder and drop their embeddings."""
    moved: dict[str, str] = {}
    failed: dict[str, str] = {}
    for raw in body.paths:
        try:
            source = _allowed(state, raw, image=True)
            target = await asyncio.to_thread(move_to_trash, source, state.settings.trash_dir)
        except (HTTPException, OSError) as exc:
            failed[raw] = exc.detail if isinstance(exc, HTTPException) else str(exc)
        else:
            moved[str(source)] = str(target)
    await delete_embeddings(session, [Path(p) for p in moved])
    return TrashResultOut(moved=moved, failed=failed)


def create_app(
    settings: DuplicateViewerSettings | None = None,
    cnn_factory: CnnFactory = _default_cnn_factory,
) -> FastAPI:
    """Create the duplicate viewer app (API + built frontend, if present)."""
    state = AppState(settings or DuplicateViewerSettings(), cnn_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await state.jobs.cancel_all()
        await state.engine.dispose()

    app = FastAPI(title="YAMM Duplicate Viewer", lifespan=lifespan)
    app.state.yamm = state
    app.include_router(api)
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
        filename="duplicate_viewer.log",
    )
    settings = DuplicateViewerSettings.from_config(config)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
