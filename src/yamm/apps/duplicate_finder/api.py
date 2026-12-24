# The router factory's dependency aliases (``Annotated[..., Depends(arg)]``) use its own
# arguments, so they cannot be module-level type aliases; FastAPI resolves them at runtime.
# pyright: reportInvalidTypeForm=false
"""Router of the duplicate finder (``/api/duplicates``), hosted by the thumbnail viewer.

Scans compare catalog images (a folder and/or tags of the catalog): stored embeddings are
reused, new or changed files are encoded with the CNN, which is loaded lazily on the first
scan, so the hosting app starts without the ``ml`` extra. An analysis job only encodes
the catalog images without a current embedding (queued after each import, so the
similar-image search knows new images). Duplicates are deleted through the catalog
(``/api/catalog/images/delete``), which also moves the sidecars.
"""

import asyncio
import importlib.util
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.duplicate_finder.schemas import (
    AnalysisResultOut,
    DuplicateFileOut,
    JobOut,
    ScanMatch,
    ScanProgressOut,
    ScanRequest,
    ScanResultOut,
    StatsOut,
    VariantGroupOut,
    VariantsIn,
    VariantsRemovedOut,
)
from yamm.apps.duplicate_finder.service import (
    ScanProgress,
    SourceFile,
    encode_outdated,
    group_by_name,
    group_duplicates,
    scan_files,
)
from yamm.apps.duplicate_finder.variants import (
    VariantError,
    drop_variants,
    mark_variants,
    unmark_variants,
    variant_rules,
)
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, image_paths
from yamm.apps.thumbnail_viewer.models import DAMAGE_UNREADABLE, CatalogImage
from yamm.apps.thumbnail_viewer.thumbnail_cache import image_thumbnail
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobRunner, JobStatus, Resumer, Work
from yamm.shared.media import file_info

if TYPE_CHECKING:
    from imagededup.methods import CNN

#: job kind of a duplicate scan
SCAN = "duplicate_scan"
#: job kind of analysing (encoding) catalog images without comparing them
ANALYSIS = "duplicate_analysis"

type CnnFactory = Callable[[], CNN]
type SessionGetter = Callable[..., AsyncIterator[AsyncSession]]


def default_cnn_factory() -> CNN:
    """Load the ResNet-50 extractor (requires ``uv sync --extra ml``)."""
    try:
        from yamm.apps.duplicate_finder.features import create_cnn
    except ImportError as exc:
        raise RuntimeError("ML dependencies missing, run: uv sync --extra ml") from exc
    return create_cnn()


def ml_installed() -> bool:
    """Whether the ``ml`` extra (torch, imagededup) is installed."""
    return all(importlib.util.find_spec(name) is not None for name in ("torch", "imagededup"))


@dataclass(frozen=True, slots=True)
class ThumbnailInput:
    """Analyse catalog images from their cached thumbnails instead of the files.

    The CNN works on 224 px anyway; the thumbnail (rendered if missing, like the
    maintenance job does) spares decoding big or odd originals in the analysis.
    """

    cache_dir: Path
    #: database name of the catalog (its folder in the cache)
    database: str
    size: int = 256

    @property
    def model_suffix(self) -> str:
        """Mark of the embeddings computed from these thumbnails (``@thumb256``)."""
        return f"@thumb{self.size}"

    async def source(self, session: AsyncSession, files: Sequence[Path]) -> SourceFile:
        """Return the thumbnail to read for each of ``files`` (files not in the catalog: itself)."""
        ids = await catalog_image_ids(session, files)
        companions = await companion_paths(session, files)
        posters = await poster_times(session, files)

        def read(path: Path) -> Path:
            if (image_id := ids.get(path)) is None:
                return path
            companion = companions.get(path)
            return image_thumbnail(
                path,
                self.cache_dir,
                self.database,
                image_id,
                self.size,
                companion,
                posters.get(path),
            ).path

        return read


class DuplicateFinder:
    """Long-lived state of the duplicate finder: its job queue and the lazily loaded CNN."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobRunner,
        cnn_factory: CnnFactory = default_cnn_factory,
        thumbnails: ThumbnailInput | None = None,
    ) -> None:
        """Keep the collaborators (no I/O happens here).

        With ``thumbnails`` the CNN reads the images' thumbnails instead of the files.
        """
        self.session_factory = session_factory
        #: own queue: a long scan never delays imports or exports
        self.jobs = jobs
        self.thumbnails = thumbnails
        self._cnn_factory = cnn_factory
        self._cnn: CNN | None = None
        self._cnn_lock = asyncio.Lock()

    async def cnn(self) -> CNN:
        """Return the CNN, loading model weights on first use."""
        async with self._cnn_lock:
            if self._cnn is None:
                self._cnn = await asyncio.to_thread(self._cnn_factory)
            return self._cnn

    @property
    def available(self) -> bool:
        """Whether images can be analysed (the ``ml`` extra or a test CNN is there)."""
        return self._cnn_factory is not default_cnn_factory or ml_installed()

    def submit(self, request: ScanRequest) -> Job:
        """Queue a scan (cancellable; progress in ``job.progress``)."""
        progress, token = ScanProgress(), CancelToken()
        return self.jobs.submit(
            SCAN,
            request.model_dump(mode="json"),
            self._work(request, progress, token),
            progress=progress,
            cancel_token=token,
        )

    def submit_analysis(self) -> Job:
        """Queue analysing the catalog images without a current embedding.

        A queued analysis is reused; while one runs, another one is queued (it covers
        images imported meanwhile and only encodes what the running one left).
        """
        queued = (j for j in self.jobs.list() if j.kind == ANALYSIS)
        if (job := next((j for j in queued if j.status == JobStatus.QUEUED), None)) is not None:
            return job
        progress, token = ScanProgress(), CancelToken()
        return self.jobs.submit(
            ANALYSIS,
            {},
            lambda: self._analyse(progress, token),
            progress=progress,
            cancel_token=token,
        )

    def pending_analysis(self) -> Job | None:
        """Return a queued or running analysis."""
        jobs = self.jobs.list()
        return next((j for j in jobs if j.kind == ANALYSIS and j.status in ACTIVE), None)

    def resumers(self) -> dict[str, Resumer]:
        """Rerun interrupted scans and analyses after a restart (stored embeddings are reused)."""

        def resume(job: Job) -> Work:
            job.progress, job.cancel_token = ScanProgress(), CancelToken()
            request = ScanRequest.model_validate(job.params)
            return self._work(request, job.progress, job.cancel_token)

        def resume_analysis(job: Job) -> Work:
            progress, token = ScanProgress(), CancelToken()
            job.progress, job.cancel_token = progress, token
            return lambda: self._analyse(progress, token)

        return {SCAN: resume, ANALYSIS: resume_analysis}

    @property
    def _model_suffix(self) -> str:
        return self.thumbnails.model_suffix if self.thumbnails is not None else ""

    async def _source(self, session: AsyncSession, files: Sequence[Path]) -> SourceFile | None:
        if self.thumbnails is None:
            return None
        return await self.thumbnails.source(session, files)

    def _work(self, request: ScanRequest, progress: ScanProgress, token: CancelToken) -> Work:
        return lambda: self._scan(request, progress, token)

    async def _analyse(self, progress: ScanProgress, token: CancelToken) -> AnalysisResultOut:
        """Background work of an analysis job: encode and store, no comparison."""
        async with self.session_factory() as session:
            files = await catalog_files(session)
            await encode_outdated(
                session,
                self.cnn,
                files,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
                source=await self._source(session, files),
                model_suffix=self._model_suffix,
            )
            await session.commit()
        progress.phase = "done"
        return AnalysisResultOut(
            images=progress.total,
            reused=progress.reused,
            encoded=progress.encoded,
            unreadable=progress.unreadable,
        )

    async def _scan(
        self, request: ScanRequest, progress: ScanProgress, token: CancelToken
    ) -> ScanResultOut:
        """Background work of a scan job: encode, store, find and group duplicates.

        A scan by name compares file names only (no CNN, unreadable images included).
        """
        by_name = request.match != ScanMatch.CONTENT
        async with self.session_factory() as session:
            progress.phase = "checking"
            image_filter = request.to_filter()
            if not by_name:
                image_filter = replace(image_filter, skip_unreadable=True)
            files = await image_paths(session, image_filter)

            def existing() -> list[Path]:
                found = []
                for file in files:
                    token.check()
                    if file.is_file():
                        found.append(file)
                return found

            files = await asyncio.to_thread(existing)
            if by_name:
                progress.total = count = len(files)
                progress.phase = "comparing"
                with_extension = request.match == ScanMatch.NAME
                groups = group_by_name(files, with_extension=with_extension)
                ids = await catalog_image_ids(session, [p for g in groups for p in g])
                return await self._result(request, progress, count, 0, groups, ids)
            count, encoded, matches = await scan_files(
                session,
                self.cnn,
                files,
                min_similarity=request.min_similarity,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
                source=await self._source(session, files),
                model_suffix=self._model_suffix,
            )
            await session.commit()
            rules = await variant_rules(session, matches.keys())
            matches, variant_pairs = drop_variants(matches, rules)
            groups = group_duplicates(matches)
            ids = await catalog_image_ids(session, [p for g in groups for p in g])
        return await self._result(
            request, progress, count, encoded, groups, ids, variant_pairs=variant_pairs
        )

    @staticmethod
    async def _result(
        request: ScanRequest,
        progress: ScanProgress,
        count: int,
        encoded: int,
        groups: Sequence[Sequence[Path]],
        ids: Mapping[Path, int],
        *,
        variant_pairs: int = 0,
    ) -> ScanResultOut:
        """Describe the groups: files of catalog images, best to keep first."""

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
            match=request.match,
            variant_pairs=variant_pairs,
        )


async def catalog_files(session: AsyncSession) -> list[Path]:
    """Return the existing, readable files of all catalog images (rejected ones included)."""
    files = await image_paths(session, ImageFilter(include_rejected=True, skip_unreadable=True))
    return await asyncio.to_thread(lambda: [f for f in files if f.is_file()])


async def catalog_image_ids(session: AsyncSession, paths: Sequence[Path]) -> dict[Path, int]:
    """Return the catalog image of each file (the lowest id among Darktable versions)."""
    found: dict[Path, int] = {}
    for start in range(0, len(paths), _ID_CHUNK):
        found |= await _image_ids(session, list(paths[start : start + _ID_CHUNK]))
    return found


#: paths per lookup (asyncpg allows 32767 parameters)
_ID_CHUNK = 5000


async def companion_paths(session: AsyncSession, paths: Sequence[Path]) -> dict[Path, Path]:
    """Return the JPEG of each RAW+JPEG pair among the catalog files ``paths``."""
    found: dict[Path, Path] = {}
    for start in range(0, len(paths), _ID_CHUNK):
        chunk = [str(p) for p in paths[start : start + _ID_CHUNK]]
        rows = await session.execute(
            select(CatalogImage.path, CatalogImage.companion_path).where(
                CatalogImage.path.in_(chunk), CatalogImage.companion_path.is_not(None)
            )
        )
        found |= {Path(path): Path(companion) for path, companion in rows if companion}
    return found


async def poster_times(session: AsyncSession, paths: Sequence[Path]) -> dict[Path, float]:
    """Return the poster frame chosen by hand of each video among the catalog files ``paths``."""
    found: dict[Path, float] = {}
    for start in range(0, len(paths), _ID_CHUNK):
        chunk = [str(p) for p in paths[start : start + _ID_CHUNK]]
        rows = await session.execute(
            select(CatalogImage.path, func.min(CatalogImage.poster_time))
            .where(CatalogImage.path.in_(chunk), CatalogImage.poster_time.is_not(None))
            .group_by(CatalogImage.path)
        )
        found |= {Path(path): poster for path, poster in rows if poster is not None}
    return found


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


def job_out(job: Job) -> JobOut:
    """Describe a job of the duplicate finder's queue (also used by the semantic search)."""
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
        scope=_scope(job),
    )


def _scope(job: Job) -> str | None:
    """Describe the images a scan compares (from its stored parameters)."""
    if job.kind != SCAN:
        return None
    try:
        return ScanRequest.model_validate(job.params).describe()
    except ValueError:
        return None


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
    async def stats(session: session_dep, finder: finder_dep) -> StatsOut:
        """Return the number of stored embeddings and of catalog images without one."""
        count = await session.scalar(select(func.count()).select_from(ImageEmbedding))
        unanalysed = await session.scalar(
            select(func.count(func.distinct(CatalogImage.path))).where(
                CatalogImage.missing.is_(False),
                CatalogImage.file_damage.is_distinct_from(DAMAGE_UNREADABLE),
                ~select(ImageEmbedding.file_path)
                .where(ImageEmbedding.file_path == CatalogImage.path)
                .exists(),
            )
        )
        return StatsOut(
            embeddings=count or 0, unanalysed=unanalysed or 0, available=finder.available
        )

    @router.post("/analyse", status_code=status.HTTP_202_ACCEPTED)
    async def start_analysis(finder: finder_dep) -> JobOut:
        """Analyse the catalog images without a current embedding in the background."""
        if not finder.available:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "ML dependencies missing, run: uv sync --extra ml",
            )
        return job_out(finder.submit_analysis())

    @router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
    async def start_scan(body: ScanRequest, finder: finder_dep) -> JobOut:
        """Start a background duplicate scan of catalog images."""
        return job_out(finder.submit(body))

    @router.post("/variants")
    async def add_variants(body: VariantsIn, session: session_dep) -> VariantGroupOut:
        """Make the images one variant group: the scan no longer pairs them with each other."""
        try:
            group = await mark_variants(session, body.image_ids)
        except VariantError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        return VariantGroupOut(group_id=group.group_id, images=group.images)

    @router.post("/variants/remove")
    async def remove_variants(body: VariantsIn, session: session_dep) -> VariantsRemovedOut:
        """Take the images out of their variant groups."""
        return VariantsRemovedOut(removed=await unmark_variants(session, body.image_ids))

    @router.get("/jobs")
    async def list_jobs(finder: finder_dep) -> list[JobOut]:
        """Return all known scans and analyses, newest first.

        Jobs of other kinds sharing the queue (the semantic search's analysis) are left out.
        """
        return [job_out(j) for j in finder.jobs.list() if j.kind in (SCAN, ANALYSIS)]

    @router.post("/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, finder: finder_dep) -> JobOut:
        """Stop a queued or running scan; embeddings computed so far stay stored."""
        if (job := finder.jobs.get(job_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        if not finder.jobs.cancel(job_id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"job is {job.status.value}")
        return job_out(job)

    @router.get("/jobs/{job_id}")
    async def get_job(job_id: str, finder: finder_dep) -> JobOut:
        """Return a single scan including its result once finished."""
        if (job := finder.jobs.get(job_id)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        return job_out(job)

    return router
