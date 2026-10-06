"""FastAPI application for the thumbnail viewer.

* ``/api/dirs|images|thumbnail|image``: file system browsing below ``<Media> Root``
* ``/api/upscale``: queue catalog images or files for Upscayl (one image at a time)
* ``/api/prompts/...``: the prompt manager's router (prompt sidecars of catalog images)
* ``/api/duplicates/...``: the duplicate finder's router (CNN scans of catalog images)
* ``/api/backup``: database backups (``pg_dump``), also on a schedule
* ``/api/catalog/...``: the Darktable catalog (search, tags, folders, sync) plus YAMM's
  own tags (create/rename/delete, assign/remove); catalog images are served by id, so
  their folders need not be configured as media roots
* ``/``: the built React UI (``frontend/dist``), if present
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from yamm.apps.duplicate_finder.api import CnnFactory, default_cnn_factory
from yamm.apps.duplicate_finder.api import create_router as create_duplicate_router
from yamm.apps.prompt_manager.api import create_router as create_prompt_router
from yamm.apps.thumbnail_viewer import backup_api, catalog_api, manage_api, upscale_api
from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    get_duplicates,
    get_media,
    get_session,
)
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging
from yamm.shared.media_api import create_media_router

__all__ = ["create_app", "get_session", "run"]

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


api = APIRouter(prefix="/api")


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


def create_app(
    settings: ThumbnailViewerSettings | None = None,
    cnn_factory: CnnFactory = default_cnn_factory,
) -> FastAPI:
    """Create the thumbnail viewer app (API + built frontend, if present).

    Without ``settings`` the active config file is used, as by :func:`run`.
    ``cnn_factory`` loads the duplicate finder's CNN on the first scan.
    """
    state = AppState(
        settings or ThumbnailViewerSettings.from_config(load_default_config()), cnn_factory
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # one server per database: a second one would resume the same jobs
        lock = InstanceLock(state.engine)
        try:
            await lock.acquire()
        except InstanceLockedError:
            await state.engine.dispose()
            raise
        # jobs interrupted by the last shutdown continue where possible
        await state.jobs.restore(manage_api.resumers(state) | backup_api.resumers())
        await state.upscale_jobs.restore(upscale_api.resumers(state))
        await state.duplicates.jobs.restore(state.duplicates.resumers())
        scheduler = asyncio.create_task(backup_api.run_scheduler(state))
        yield
        scheduler.cancel()
        await state.jobs.cancel_all()
        await state.upscale_jobs.cancel_all()
        await state.duplicates.jobs.cancel_all()
        await lock.release()
        await state.engine.dispose()

    app = FastAPI(title="YAMM Thumbnail Viewer", lifespan=lifespan)
    app.state.yamm = state
    app.include_router(api)
    app.include_router(catalog_api.router)
    app.include_router(manage_api.router)
    app.include_router(backup_api.router)
    app.include_router(create_prompt_router(get_session))
    app.include_router(create_duplicate_router(get_session, get_duplicates))
    app.include_router(upscale_api.router)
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
