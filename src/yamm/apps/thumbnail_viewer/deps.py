"""Shared state and FastAPI dependencies of the thumbnail viewer routers."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.api import CnnFactory, DuplicateFinder, default_cnn_factory
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.database import create_engine, create_session_factory, session_scope
from yamm.shared.job_store import SqlJobStore
from yamm.shared.jobs import ACTIVE, Job, JobRunner
from yamm.shared.media_api import MediaSettings


class AppState:
    """Long-lived objects shared by all requests."""

    def __init__(
        self, settings: ThumbnailViewerSettings, cnn_factory: CnnFactory = default_cnn_factory
    ) -> None:
        """Create engine, session factory and job runners (no I/O happens here)."""
        self.settings = settings
        self.engine = create_engine(settings.database)
        self.session_factory = create_session_factory(self.engine)
        store = SqlJobStore(self.session_factory, "thumbnail_viewer")
        #: imports, checks and exports run one after another
        self.jobs = JobRunner(store=store)
        #: separate queue so a long upscale run never delays the catalog jobs
        self.upscale_jobs = JobRunner(store=store)
        #: duplicate scans, also with their own queue
        self.duplicates = DuplicateFinder(self.session_factory, JobRunner(store=store), cnn_factory)

    def pending(self, kind: str) -> Job | None:
        """Return a queued or running catalog job of ``kind``."""
        return next((j for j in self.jobs.list() if j.kind == kind and j.status in ACTIVE), None)


def get_state(request: Request) -> AppState:
    """Return the application state."""
    return request.app.state.yamm


def get_duplicates(state: Annotated[AppState, Depends(get_state)]) -> DuplicateFinder:
    """Return the duplicate finder."""
    return state.duplicates


def get_media(state: Annotated[AppState, Depends(get_state)]) -> MediaSettings:
    """Return the media settings for the shared browse endpoints."""
    return state.settings.media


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
