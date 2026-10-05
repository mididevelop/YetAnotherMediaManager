"""FastAPI application for the thumbnail viewer.

Serves the shared media API under ``/api`` and, if built, the React UI from
``frontend/dist``.
"""

from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.staticfiles import StaticFiles

from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.config import load_default_config
from yamm.shared.logging import configure_logging
from yamm.shared.media_api import MediaSettings, create_media_router

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"

api = APIRouter(prefix="/api")


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


def get_media(request: Request) -> MediaSettings:
    """Return the media settings for the shared browse endpoints."""
    settings: ThumbnailViewerSettings = request.app.state.settings
    return settings.media


def create_app(settings: ThumbnailViewerSettings | None = None) -> FastAPI:
    """Create the thumbnail viewer app (API + built frontend, if present)."""
    app = FastAPI(title="YAMM Thumbnail Viewer")
    app.state.settings = settings or ThumbnailViewerSettings()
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
        Path(log_dir) if log_dir else None,
        filename="thumbnail_viewer.log",
    )
    settings = ThumbnailViewerSettings.from_config(config)
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
