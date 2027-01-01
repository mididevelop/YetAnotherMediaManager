"""FastAPI application for the thumbnail viewer.

* ``/api/dirs|images|thumbnail|image``: file system browsing below ``<Media> Root``
* ``/api/upscale``: queue catalog images or files for Upscayl (one image at a time)
* ``/api/files/...``: the file manager of the folder view (create, rename, move)
* ``/api/prompts/...``: the prompt manager's router (prompt sidecars of catalog images)
* ``/api/duplicates/...``: the duplicate finder's router (CNN scans of catalog images)
* ``/api/search/...``: the semantic search's router (analysis of catalog images)
* ``/api/captions/...``: the captioner's router (titles and descriptions by a VLM)
* ``/api/names``: names of artists, series and characters in paths and the tags they give
* ``/api/backup``: database backups (``pg_dump``), also on a schedule
* ``/api/maintenance``: scheduled database maintenance of every catalog
* ``/api/status``: health of the installation (database, backup, agent, jobs, disks)
* ``/api/catalogs``: list, create, change, delete and switch catalogs (one database each)
* ``/api/catalog/...``: the Darktable catalog (search, tags, folders, sync) plus YAMM's
  own tags (create/rename/delete, assign/remove); catalog images are served by id, so
  their folders need not be configured as media roots
* ``/``: the built React UI (``frontend/dist``), if present
"""

import argparse
import asyncio
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from yamm import __version__
from yamm.apps.captioner.api import create_router as create_caption_router
from yamm.apps.captioner.jobs import CaptionerFactory, default_captioner_factory
from yamm.apps.duplicate_finder.api import CnnFactory, default_cnn_factory
from yamm.apps.duplicate_finder.api import create_router as create_duplicate_router
from yamm.apps.prompt_manager.api import create_router as create_prompt_router
from yamm.apps.semantic_search.analysis import EncoderFactory, default_encoder_factory
from yamm.apps.semantic_search.api import create_router as create_search_router
from yamm.apps.thumbnail_viewer import (
    about_api,
    artists_api,
    backup_api,
    catalog_api,
    catalogs_api,
    collections_api,
    exchange_api,
    files_api,
    gifjoin_api,
    gps_api,
    imagevideo_api,
    jobs_api,
    maintenance_api,
    manage_api,
    names_api,
    playback,
    poster_api,
    rename_api,
    series_api,
    status_api,
    trash_api,
    undo_api,
    upscale_api,
    video_upscale,
    watch_api,
)
from yamm.apps.thumbnail_viewer.auth import basic_auth
from yamm.apps.thumbnail_viewer.catalogs_api import CATALOG_HEADER
from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    get_captioner,
    get_duplicates,
    get_media,
    get_search,
    get_session,
    offers_feature,
    require_feature,
)
from yamm.apps.thumbnail_viewer.lifecycle import open_initial, preflight
from yamm.apps.thumbnail_viewer.origin import same_origin_only
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.catalog_profile import Feature
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.logging import configure_logging, get_logger
from yamm.shared.media import in_container
from yamm.shared.media_api import create_media_router

__all__ = ["create_app", "get_session", "run"]

log = get_logger(__name__)

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


api = APIRouter(prefix="/api")


class FrontendFiles(StaticFiles):
    """The built UI; ``index.html`` is revalidated on every load.

    Without ``Cache-Control`` browsers may keep ``index.html`` for a while and keep
    loading the previous build after an update. The bundles under ``assets/`` carry a
    content hash in their name and may stay cached.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Serve ``path``; everything outside ``assets/`` with ``no-cache``."""
        response = await super().get_response(path, scope)
        if not path.startswith("assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response


@api.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@api.get("/version")
async def app_version() -> dict[str, str]:
    """Return the installed YAMM version (Semantic Versioning, from the git tag)."""
    return {"version": __version__}


def create_app(
    settings: ThumbnailViewerSettings | None = None,
    cnn_factory: CnnFactory = default_cnn_factory,
    encoder_factory: EncoderFactory = default_encoder_factory,
    captioner_factory: CaptionerFactory = default_captioner_factory,
) -> FastAPI:
    """Create the thumbnail viewer app (API + built frontend, if present).

    Without ``settings`` the active config file is used, as by :func:`run`.
    ``cnn_factory`` loads the duplicate finder's CNN on the first scan,
    ``encoder_factory`` the semantic search's model on its first analysis,
    ``captioner_factory`` the captioner's model for each captioning run.
    """
    state = AppState(
        settings or ThumbnailViewerSettings.from_config(load_default_config()),
        cnn_factory,
        encoder_factory,
        captioner_factory,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # one server per catalog (instance lock): a second one would resume the same
        # jobs; jobs interrupted by the last shutdown continue where possible
        log.info("YAMM %s starting", __version__)
        await open_initial(state)
        log.info("YAMM %s ready, catalog %s", __version__, state.catalog.database)
        # every catalog's maintenance schedule, whichever catalog is in use
        schedulers: list[asyncio.Task[None]] = []
        if state.settings.maintenance:
            schedulers.append(asyncio.create_task(maintenance_api.run_scheduler(state)))
        if state.settings.trash.state_file is not None:
            schedulers.append(asyncio.create_task(trash_api.run_scheduler(state)))
        yield
        for scheduler in schedulers:
            scheduler.cancel()
        await state.maintenance_jobs.cancel_all()
        await state.context.close()

    app = FastAPI(title="YAMM Thumbnail Viewer", lifespan=lifespan)
    app.state.yamm = state

    @app.middleware("http")
    async def name_the_catalog(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers[CATALOG_HEADER] = state.catalog.database
        return response

    # no request of another site may change anything (CSRF), with or without password
    app.middleware("http")(same_origin_only)

    if state.settings.password:
        # added last, so it runs first: nothing is answered without the password
        app.middleware("http")(basic_auth(state.settings.user, state.settings.password))

    app.include_router(api)
    app.include_router(catalogs_api.router)
    app.include_router(catalog_api.router)
    app.include_router(manage_api.router)
    app.include_router(collections_api.router)
    app.include_router(undo_api.router)
    app.include_router(series_api.router)
    app.include_router(names_api.router)
    app.include_router(artists_api.router)
    app.include_router(backup_api.router)
    app.include_router(status_api.router)
    app.include_router(about_api.router)
    app.include_router(maintenance_api.router)
    app.include_router(trash_api.router)
    app.include_router(jobs_api.router)
    app.include_router(watch_api.router)
    app.include_router(files_api.router)
    app.include_router(exchange_api.router)
    app.include_router(rename_api.router)
    app.include_router(
        create_prompt_router(
            get_session, manage_api.writable_trash_dir, require_feature(Feature.PROMPTS)
        )
    )
    app.include_router(create_duplicate_router(get_session, get_duplicates))
    app.include_router(
        create_search_router(
            get_session,
            get_search,
            offers_feature(Feature.CAPTIONER),
            offers_feature(Feature.NAME_TAGS),
        )
    )
    app.include_router(
        create_caption_router(
            get_captioner,
            get_session,
            offers_feature(Feature.PROMPTS),
            offers_feature(Feature.CAPTIONER),
        )
    )
    app.include_router(playback.router)
    app.include_router(poster_api.router)
    app.include_router(gps_api.router)
    app.include_router(gifjoin_api.router)
    app.include_router(imagevideo_api.router)
    app.include_router(video_upscale.router)  # before upscale_api's /{job_id}
    app.include_router(upscale_api.router)
    app.include_router(create_media_router(get_media), prefix="/api")
    if FRONTEND_DIST.is_dir():
        app.mount("/", FrontendFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


@friendly_errors
def run(argv: list[str] | None = None) -> None:
    """Start the server with settings from ``config/yamm.json`` or ``yamm.conf`` (``$YAMM_CONFIG``).

    ``--catalog`` opens another catalog than the one in use (e.g. a test catalog next
    to the main server, with ``--port``).
    """
    import uvicorn

    parser = argparse.ArgumentParser(description="YAMM thumbnail viewer server.")
    add_catalog_argument(parser)
    parser.add_argument("--host", help="address to listen on (default: from the config)")
    parser.add_argument("--port", type=int, help="port (default: from the config)")
    args = parser.parse_args(argv)
    config = load_default_config()
    log_dir = config.get("LogDir")
    configure_logging(
        config.get("LogLevel", "INFO"),
        resolve_path(config, log_dir) if log_dir else None,
        filename="thumbnail_viewer.log",
    )
    settings = ThumbnailViewerSettings.from_config(config)
    # --catalog looks the catalog up: only the server must be reachable for that
    if args.catalog:
        if problem := asyncio.run(preflight(settings.database, check_lock=False)):
            sys.exit(f"YAMM cannot start: {problem}")
        settings = replace(settings, database=cli_database(config, args.catalog))
    if problem := asyncio.run(preflight(settings.database)):
        sys.exit(f"YAMM cannot start: {problem}")
    host = args.host or settings.host
    # in a container the published port decides who reaches it (YAMM_BIND), not the host
    local = host in {"127.0.0.1", "localhost", "::1"} or in_container()
    if not local and not settings.password:
        log.warning(
            "listening on %s without a password: everyone who reaches this server can edit "
            "and delete images (set <ThumbnailViewer> Password)",
            host,
        )
    uvicorn.run(create_app(settings), host=host, port=args.port or settings.port)
