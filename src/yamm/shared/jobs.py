"""Background job runner for long, resource-heavy work, optionally persisted.

Jobs run strictly one after another per runner (CPU/GPU bound work such as CNN encoding
or upscaling would only slow each other down). With a :class:`JobStore` every job is
saved on each status change, its ``progress`` every few seconds while it runs and once
more when the server shuts down. After a restart :meth:`JobRunner.restore` reloads the
history and resumes jobs that were queued or running, via a per-kind :data:`Resumer`.
"""

import asyncio
import contextlib
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic_core import to_jsonable_python

from yamm.shared.logging import get_logger

log = get_logger(__name__)

type Work = Callable[[], Awaitable[Any]]


class JobStatus(StrEnum):
    """Lifecycle state of a job."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


ACTIVE = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})


def _now() -> datetime:
    return datetime.now(UTC)


def jsonable(value: Any) -> Any:
    """Convert results/progress (dataclasses, pydantic models, paths …) to JSON data."""
    return to_jsonable_python(value)


@dataclass(slots=True)
class Job:
    """A unit of background work and its outcome."""

    kind: str
    params: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: JobStatus = JobStatus.QUEUED
    created_at: datetime = field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    result: Any = None
    #: optional live state the work function updates while running (e.g. a batch)
    progress: Any = None

    def snapshot(self) -> tuple[Any, Any]:
        """Return ``(progress, result)`` as JSON data (live objects or restored dicts)."""
        return jsonable(self.progress), jsonable(self.result)


class JobStore(Protocol):
    """Persistence of jobs (e.g. :class:`yamm.shared.job_store.SqlJobStore`)."""

    async def save(self, job: Job) -> None:
        """Insert or update ``job``."""
        ...

    async def load(self, kinds: Iterable[str], limit: int) -> list[Job]:
        """Return the newest ``limit`` jobs of ``kinds``, oldest first."""
        ...


#: rebuilds the work of an interrupted job (may replace ``job.progress``);
#: ``None`` means the job cannot be resumed and is marked failed
type Resumer = Callable[[Job], Work | None]


class JobRunner:
    """Queue jobs and execute them sequentially in the event loop's background."""

    def __init__(
        self,
        max_history: int = 50,
        store: JobStore | None = None,
        save_interval: float = 2.0,
    ) -> None:
        """Keep at most ``max_history`` finished jobs in memory; persist via ``store``."""
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        self._max_history = max_history
        self._store = store
        self._save_interval = save_interval

    def submit(self, kind: str, params: dict[str, Any], work: Work, *, progress: Any = None) -> Job:
        """Register a job and schedule ``work``; its return value becomes the result."""
        job = Job(kind=kind, params=params, progress=progress)
        self._schedule(job, work)
        return job

    def _schedule(self, job: Job, work: Work) -> None:
        self._jobs[job.id] = job
        self._trim()
        task = asyncio.create_task(self._run(job, work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def get(self, job_id: str) -> Job | None:
        """Return a job by id."""
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        """Return all known jobs, newest first."""
        return list(reversed(self._jobs.values()))

    async def _save(self, job: Job) -> None:
        """Persist ``job``; storage problems are logged, never fail the job."""
        if self._store is None:
            return
        try:
            await self._store.save(job)
        except Exception:
            log.exception("could not save job %s", job.id)

    async def _save_periodically(self, job: Job) -> None:
        while True:
            await asyncio.sleep(self._save_interval)
            await self._save(job)

    async def _run(self, job: Job, work: Work) -> None:
        try:
            await self._save(job)
            async with self._lock:
                job.status, job.started_at = JobStatus.RUNNING, _now()
                log.info("job %s (%s) started: %s", job.id, job.kind, job.params)
                await self._save(job)
                saver = asyncio.create_task(self._save_periodically(job))
                try:
                    job.result = await work()
                except Exception as exc:
                    job.status, job.error = JobStatus.FAILED, f"{type(exc).__name__}: {exc}"
                    log.exception("job %s failed", job.id)
                else:
                    job.status = JobStatus.DONE
                    log.info("job %s done", job.id)
                finally:
                    saver.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await saver
                job.finished_at = _now()
                await self._save(job)
        except asyncio.CancelledError:
            # Shutdown: keep the job queued/running in the store, so a restart resumes it.
            await asyncio.shield(self._save(job))
            raise

    def _trim(self) -> None:
        finished = [j.id for j in self._jobs.values() if j.finished_at is not None]
        for job_id in finished[: max(0, len(self._jobs) - self._max_history)]:
            del self._jobs[job_id]

    async def restore(self, resumers: Mapping[str, Resumer]) -> int:
        """Load the stored jobs of ``resumers``' kinds and resume interrupted ones.

        Returns the number of resumed jobs. Call once at startup, before new submits.
        """
        if self._store is None:
            return 0
        try:
            jobs = await self._store.load(resumers, self._max_history)
        except Exception:
            log.exception("could not load stored jobs")
            return 0
        resumed = 0
        for job in jobs:
            if job.status not in ACTIVE:
                self._jobs[job.id] = job
                continue
            work = resumers[job.kind](job)
            if work is None:
                job.status, job.error = JobStatus.FAILED, "interrupted by a server restart"
                job.finished_at = _now()
                self._jobs[job.id] = job
                await self._save(job)
                continue
            job.status, job.started_at = JobStatus.QUEUED, None
            log.info("resuming job %s (%s)", job.id, job.kind)
            self._schedule(job, work)
            resumed += 1
        return resumed

    async def wait_idle(self) -> None:
        """Wait until every submitted job (including ones queued meanwhile) has finished."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def cancel_all(self) -> None:
        """Cancel running/pending tasks (application shutdown); they stay resumable."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
