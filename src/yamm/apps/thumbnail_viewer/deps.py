"""Shared state and FastAPI dependencies of the thumbnail viewer routers.

Everything bound to one catalog's database (engine, job queues, duplicate finder,
semantic search, captioner, instance lock, backup schedule) lives in a :class:`CatalogContext`; the
server has one active context and swaps it when the catalog is switched in the UI. :class:`AppState`
forwards the familiar attributes (``state.jobs``, ``state.session_factory``, ...) to
the active context, so routers and jobs always use the catalog in use.
"""

import asyncio
import dataclasses
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from yamm.apps.captioner.jobs import (
    CaptionerFactory,
    ImageCaptioner,
    default_captioner_factory,
)
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.duplicate_finder.api import (
    CnnFactory,
    DuplicateFinder,
    ThumbnailInput,
    default_cnn_factory,
)
from yamm.apps.semantic_search.analysis import (
    EncoderFactory,
    SemanticSearch,
    default_encoder_factory,
)
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.backup import database_of
from yamm.shared.catalog_profile import Feature, has_feature, refusal
from yamm.shared.catalogs import DEFAULT_NAME, Catalog, CatalogManager, read_catalog
from yamm.shared.database import (
    DatabaseSettings,
    create_engine,
    create_session_factory,
    session_scope,
)
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.instance import InstanceLock
from yamm.shared.job_store import SqlJobStore
from yamm.shared.jobs import ACTIVE, Job, JobRunner
from yamm.shared.logging import get_logger
from yamm.shared.media_api import MediaSettings
from yamm.shared.raw import reads_raw

log = get_logger(__name__)

#: started when a context opens (restoring jobs, the backup schedule), see ``api.py``
Starter = Callable[["AppState"], Coroutine[Any, Any, list[asyncio.Task[None]]]]


class CatalogContext:
    """The objects bound to one catalog's database."""

    def __init__(
        self,
        database: DatabaseSettings,
        cnn_factory: CnnFactory,
        thumbnails: ThumbnailInput | None = None,
        search: SearchSettings | None = None,
        encoder_factory: EncoderFactory = default_encoder_factory,
        search_thumbnails: ThumbnailInput | None = None,
        captions: CaptionSettings | None = None,
        captioner_factory: CaptionerFactory = default_captioner_factory,
    ) -> None:
        """Create engine, session factory and job runners (no I/O happens here).

        ``thumbnails`` (cache folder of this catalog) lets the duplicate analysis read
        thumbnails, ``search_thumbnails`` the semantic search's analysis.
        """
        self.database = database
        self.engine: AsyncEngine = create_engine(database)
        self.session_factory: async_sessionmaker[AsyncSession] = create_session_factory(self.engine)
        store = SqlJobStore(self.session_factory, "thumbnail_viewer")
        #: the stored jobs of all queues (pruning, clearing the history)
        self.job_store = store
        #: imports, checks and exports run one after another
        self.jobs = JobRunner(store=store, after_job=self._analyze_changes)
        #: separate queue so a long upscale run never delays the catalog jobs
        self.upscale_jobs = JobRunner(store=store, after_job=self._analyze_changes)
        #: browser-playable video copies; a transcode takes minutes (not stored: lost on restart)
        self.playback_jobs = JobRunner()
        #: joining GIF snippets (not stored: lost on restart)
        self.gifjoin_jobs = JobRunner()
        #: videos made from images (not stored: lost on restart)
        self.imagevideo_jobs = JobRunner()
        #: duplicate scans, also with their own queue
        self.duplicates = DuplicateFinder(
            self.session_factory,
            JobRunner(store=store, after_job=self._analyze_changes),
            cnn_factory,
            thumbnails,
        )
        #: semantic search; its analysis shares the duplicate finder's queue (CPU-bound)
        self.search = SemanticSearch(
            self.session_factory,
            self.duplicates.jobs,
            search or SearchSettings(),
            encoder_factory,
            search_thumbnails,
            # the prompt phrases: hours at first, they wait for the analyses
            phrase_jobs=JobRunner(store=store, after_job=self._analyze_changes),
        )
        #: image captioner; its own queue, a run takes hours for many images
        self.captions = ImageCaptioner(
            self.session_factory,
            JobRunner(store=store, after_job=self._analyze_changes),
            captions or CaptionSettings(),
            captioner_factory,
            self.search.encode_texts,
            self.search.settings.model,
        )
        self.lock = InstanceLock(self.engine)
        #: name, colour and file protection (read when the context opens)
        self.catalog = Catalog(database_of(database), DEFAULT_NAME)
        self.tasks: list[asyncio.Task[None]] = []

    async def _analyze_changes(self, _job: Job) -> None:
        """Analyse the tables a finished job changed noticeably (planner statistics)."""
        await analyze_changed(self.engine)

    @property
    def queues(self) -> tuple[tuple[str, JobRunner], ...]:
        """Return the job queues of this catalog with their names (as the UI shows them)."""
        return (
            ("Katalog", self.jobs),
            ("Hochskalieren", self.upscale_jobs),
            ("Videos", self.playback_jobs),
            ("GIFs", self.gifjoin_jobs),
            ("Bildvideos", self.imagevideo_jobs),
            ("Analyse", self.duplicates.jobs),
            ("Prompt-Phrasen", self.search.phrase_jobs),
            ("Bildmodell", self.captions.jobs),
        )

    @property
    def runners(self) -> tuple[JobRunner, ...]:
        """Return the job queues of this catalog."""
        return tuple(runner for _, runner in self.queues)

    def active_jobs(self) -> list[Job]:
        """Return the queued or running jobs of all queues."""
        return [j for runner in self.runners for j in runner.list() if j.status in ACTIVE]

    async def close(self) -> None:
        """Stop tasks and jobs, give the lock back and close the connections."""
        for task in self.tasks:
            task.cancel()
        for runner in self.runners:
            await runner.cancel_all()
        await self.lock.release()
        await self.engine.dispose()


class AppState:
    """Long-lived objects shared by all requests."""

    def __init__(
        self,
        settings: ThumbnailViewerSettings,
        cnn_factory: CnnFactory = default_cnn_factory,
        encoder_factory: EncoderFactory = default_encoder_factory,
        captioner_factory: CaptionerFactory = default_captioner_factory,
    ) -> None:
        """Create the context of the catalog in ``settings`` (no I/O happens here)."""
        self.settings = settings
        self.cnn_factory = cnn_factory
        self.encoder_factory = encoder_factory
        self.captioner_factory = captioner_factory
        #: ``None``: catalogs cannot be listed, created or switched (apps built in tests)
        self.catalogs = CatalogManager(settings.catalogs) if settings.catalogs else None
        self.context = self.new_context(settings.database)
        #: database maintenance of every catalog (not only the one in use; not stored: the
        #: schedule starts an interrupted run again)
        self.maintenance_jobs = JobRunner()
        #: serialises switching (and creating/deleting, which looks at the active catalog)
        self.switching = asyncio.Lock()

    def new_context(self, database: DatabaseSettings) -> CatalogContext:
        """Create the objects of the catalog in ``database`` (not opened yet)."""
        # the semantic search always reads thumbnails: its model works on 224 px
        cached = ThumbnailInput(
            self.settings.cache_dir, database_of(database), self.settings.pregen_sizes[0]
        )
        return CatalogContext(
            database,
            self.cnn_factory,
            cached if self.settings.analyse_thumbnails else None,
            self.settings.search,
            self.encoder_factory,
            cached,
            self.settings.captions,
            self.captioner_factory,
        )

    # the active catalog's objects, under their familiar names
    @property
    def database(self) -> DatabaseSettings:
        """Return the connection settings of the catalog in use."""
        return self.context.database

    @property
    def catalog(self) -> Catalog:
        """Return name, colour and options of the catalog in use."""
        return self.context.catalog

    @property
    def raw_media(self) -> bool:
        """Whether RAW files count as media here (catalog type with ``raw`` and the extra)."""
        return reads_raw(has_feature(self.catalog, Feature.RAW))

    @property
    def engine(self) -> AsyncEngine:
        """Return the engine of the catalog in use."""
        return self.context.engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        """Return the session factory of the catalog in use."""
        return self.context.session_factory

    @session_factory.setter
    def session_factory(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.context.session_factory = factory

    @property
    def jobs(self) -> JobRunner:
        """Return the catalog job queue (imports, checks, exports, backups)."""
        return self.context.jobs

    @property
    def upscale_jobs(self) -> JobRunner:
        """Return the upscale queue."""
        return self.context.upscale_jobs

    @property
    def playback_jobs(self) -> JobRunner:
        """Return the queue of playable video copies."""
        return self.context.playback_jobs

    @property
    def gifjoin_jobs(self) -> JobRunner:
        """Return the queue of joining GIF snippets."""
        return self.context.gifjoin_jobs

    @property
    def imagevideo_jobs(self) -> JobRunner:
        """Return the queue of videos made from images."""
        return self.context.imagevideo_jobs

    @property
    def duplicates(self) -> DuplicateFinder:
        """Return the duplicate finder."""
        return self.context.duplicates

    @property
    def search(self) -> SemanticSearch:
        """Return the semantic search."""
        return self.context.search

    @property
    def captions(self) -> ImageCaptioner:
        """Return the image captioner."""
        return self.context.captions

    @property
    def queues(self) -> tuple[tuple[str, JobRunner], ...]:
        """Return the queues of the catalog in use and the server's maintenance queue."""
        return (*self.context.queues, ("Wartung", self.maintenance_jobs))

    def pending(self, kind: str) -> Job | None:
        """Return a queued or running catalog job of ``kind``."""
        return next((j for j in self.jobs.list() if j.kind == kind and j.status in ACTIVE), None)

    async def open(self, context: CatalogContext, start: Starter) -> None:
        """Make ``context`` the active one: take its lock, read its info, start its jobs.

        Raises :class:`~yamm.shared.instance.InstanceLockedError` (and disposes the
        context) when another server uses that catalog; the previous context stays.
        """
        try:
            await context.lock.acquire()
            database = database_of(context.database)
            default = self.catalogs is None or database == self.catalogs.settings.default_database
            found = await read_catalog(context.engine, database, default=default)
            context.catalog = found or context.catalog
        except BaseException:
            await context.lock.release()
            await context.engine.dispose()
            raise
        self.context = context
        context.tasks = await start(self)


def get_state(request: Request) -> AppState:
    """Return the application state."""
    return request.app.state.yamm


def get_duplicates(state: Annotated[AppState, Depends(get_state)]) -> DuplicateFinder:
    """Return the duplicate finder."""
    return state.duplicates


def get_search(state: Annotated[AppState, Depends(get_state)]) -> SemanticSearch:
    """Return the semantic search."""
    return state.search


def get_captioner(state: Annotated[AppState, Depends(get_state)]) -> ImageCaptioner:
    """Return the image captioner."""
    return state.captions


def get_media(state: Annotated[AppState, Depends(get_state)]) -> MediaSettings:
    """Return the media settings for the shared browse endpoints (RAW by the catalog)."""
    return dataclasses.replace(state.settings.media, raw=state.raw_media)


async def get_session(
    state: Annotated[AppState, Depends(get_state)],
) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped session that commits on success."""
    async for session in session_scope(state.session_factory):
        yield session


StateDep = Annotated[AppState, Depends(get_state)]


def check_feature(state: AppState, feature: Feature) -> None:
    """Refuse (403) unless the catalog in use offers ``feature`` (by its type)."""
    catalog = state.catalog
    if not has_feature(catalog, feature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, refusal(catalog.name, catalog.kind, feature))


def require_feature(feature: Feature) -> Callable[[AppState], None]:
    """Refuse the request (403) unless the catalog in use has ``feature``."""

    def require(state: StateDep) -> None:
        check_feature(state, feature)

    return require


def offers_feature(feature: Feature) -> Callable[[AppState], bool]:
    """Return whether the catalog in use has ``feature`` (a dependency, never refuses)."""

    def offers(state: StateDep) -> bool:
        return has_feature(state.catalog, feature)

    return offers


# scope="function": commit before the response is sent, so a client reading right
# after a change (e.g. a page reload) sees it
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
#: the browser's key of an action that can be taken back: the requests of one action
#: (a large selection goes in parts) share one entry (``undo.py``)
UndoGroup = Annotated[str | None, Query(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
