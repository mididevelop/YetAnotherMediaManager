"""Router of the duplicate finder (``/api/duplicates``), hosted by the thumbnail viewer.

Scans compare catalog images (a folder and/or tags of the catalog): stored embeddings are
reused, new or changed files are encoded with the CNN, which is loaded lazily on the first
scan, so the hosting app starts without the ``ml`` extra. Duplicates are deleted through
the catalog (``/api/catalog/images/delete``), which also moves the sidecars.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.duplicate_finder.schemas import (
    DuplicateFileOut,
    JobOut,
    ScanProgressOut,
    ScanRequest,
    ScanResultOut,
    StatsOut,
)
from yamm.apps.duplicate_finder.service import ScanProgress, group_duplicates, scan_files
from yamm.apps.thumbnail_viewer.catalog import image_paths
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.jobs import CancelToken, Job, JobRunner, Resumer, Work
from yamm.shared.media import file_info

if TYPE_CHECKING:
    from imagededup.methods import CNN

#: job kind of a duplicate scan
SCAN = "duplicate_scan"

type CnnFactory = Callable[[], CNN]
type SessionGetter = Callable[..., AsyncIterator[AsyncSession]]


def default_cnn_factory() -> CNN:
    """Load the ResNet-50 extractor (requires ``uv sync --extra ml``)."""
    try:
        from yamm.apps.duplicate_finder.features import create_cnn
    except ImportError as exc:
        raise RuntimeError("ML dependencies missing, run: uv sync --extra ml") from exc
    return create_cnn()


class DuplicateFinder:
    """Long-lived state of the duplicate finder: its job queue and the lazily loaded CNN."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobRunner,
        cnn_factory: CnnFactory = default_cnn_factory,
    ) -> None:
        """Keep the collaborators (no I/O happens here)."""
        self.session_factory = session_factory
        #: own queue: a long scan never delays imports or exports
        self.jobs = jobs
        self._cnn_factory = cnn_factory
        self._cnn: CNN | None = None
        self._cnn_lock = asyncio.Lock()

    async def cnn(self) -> CNN:
        """Return the CNN, loading model weights on first use."""
        async with self._cnn_lock:
            if self._cnn is None:
                self._cnn = await asyncio.to_thread(self._cnn_factory)
            return self._cnn

    def submit(self, request: ScanRequest) -> Job:
        """Queue a scan (cancellable; progress in ``job.progress``)."""
        progress, token = ScanProgress(), CancelToken()
        return self.jobs.submit(
            SCAN,
            request.model_dump(),
            self._work(request, progress, token),
            progress=progress,
            cancel_token=token,
        )

    def resumers(self) -> Mapping[str, Resumer]:
        """Rerun interrupted scans after a restart (stored embeddings are reused)."""

        def resume(job: Job) -> Work:
            job.progress, job.cancel_token = ScanProgress(), CancelToken()
            request = ScanRequest.model_validate(job.params)
            return self._work(request, job.progress, job.cancel_token)

        return {SCAN: resume}

    def _work(self, request: ScanRequest, progress: ScanProgress, token: CancelToken) -> Work:
        return lambda: self._scan(request, progress, token)

    async def _scan(
        self, request: ScanRequest, progress: ScanProgress, token: CancelToken
    ) -> ScanResultOut:
        """Background work of a scan job: encode, store, find and group duplicates."""
        progress.phase = "loading"
        cnn = await self.cnn()
        token.check()
        async with self.session_factory() as session:
            files = await image_paths(session, request.to_filter())
            files = await asyncio.to_thread(lambda: [f for f in files if f.is_file()])
            count, encoded, matches = await scan_files(
                session,
                cnn,
                files,
                min_similarity=request.min_similarity,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
            )
            await session.commit()
            groups = group_duplicates(matches)
            ids = await _image_ids(session, [p for g in groups for p in g])

        def describe() -> list[list[DuplicateFileOut]]:
            described = []
            for group in groups:
                infos = sorted(
                    (file_info(p) for p in group if p.is_file() and p in ids),
                    key=lambda i: (i.pixels, i.size),
                    reverse=True,
                )
                if len(infos) > 1:
                    described.append([DuplicateFileOut.of_image(i, ids[i.path]) for i in infos])
            return described

        progress.phase = "done"
        return ScanResultOut(
            scope=request.describe(),
            image_count=count,
            groups=await asyncio.to_thread(describe),
            encoded=encoded,
        )


async def _image_ids(session: AsyncSession, paths: list[Path]) -> dict[Path, int]:
    """Return the catalog image of each file (the lowest id among Darktable versions)."""
    if not paths:
        return {}
    rows = await session.execute(
        select(CatalogImage.path, func.min(CatalogImage.id))
        .where(CatalogImage.path.in_([str(p) for p in paths]))
        .group_by(CatalogImage.path)
    )
    return {Path(path): image_id for path, image_id in rows}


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
        progress=_progress(job),
        result=job.snapshot()[1],  # live result or one restored from the database
        cancellable=job.cancellable,
    )


def _progress(job: Job) -> ScanProgressOut | None:
    progress = job.snapshot()[0]
    if not isinstance(progress, dict):
        return None
    return ScanProgressOut.model_validate(progress)


def create_router(
    get_session: SessionGetter, get_finder: Callable[..., DuplicateFinder]
) -> APIRouter:
    """Build the ``/api/duplicates`` router on the host app's dependencies."""
    router = APIRouter(prefix="/api/duplicates", tags=["duplicates"])
    # scope="function": commit before the response is sent
    session_dep = Annotated[AsyncSession, Depends(get_session, scope="function")]
    finder_dep = Annotated[DuplicateFinder, Depends(get_finder)]

    @router.get("/stats")
    async def stats(session: session_dep) -> StatsOut:
        """Return the number of stored embeddings."""
        count = await session.scalar(select(func.count()).select_from(ImageEmbedding))
        return StatsOut(embeddings=count or 0)

    @router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
    async def start_scan(body: ScanRequest, finder: finder_dep) -> JobOut:
        """Start a background duplicate scan of catalog images."""
        return _job_out(finder.submit(body))

    @router.get("/jobs")
    async def list_jobs(finder: finder_dep) -> list[JobOut]:
        """Return all known scans, newest first."""
        return [_job_out(j) for j in finder.jobs.list()]

    @router.post("/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, finder: finder_dep) -> JobOut:
        """Stop a queued or running scan; embeddings computed so far stay stored."""
        if (job := finder.jobs.get(job_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        if not finder.jobs.cancel(job_id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"job is {job.status.value}")
        return _job_out(job)

    @router.get("/jobs/{job_id}")
    async def get_job(job_id: str, finder: finder_dep) -> JobOut:
        """Return a single scan including its result once finished."""
        if (job := finder.jobs.get(job_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        return _job_out(job)

    return router
