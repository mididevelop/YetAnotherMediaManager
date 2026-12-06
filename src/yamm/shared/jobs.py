"""Background job runner for long, resource-heavy work, optionally persisted.

Jobs run strictly one after another per runner (CPU/GPU bound work such as CNN encoding
or upscaling would only slow each other down). With a :class:`JobStore` every job is
saved on each status change, its ``progress`` every few seconds while it runs and once
more when the server shuts down. After a restart :meth:`JobRunner.restore` reloads the
history and resumes jobs that were queued or running, via a per-kind :data:`Resumer`.

Jobs submitted with a :class:`CancelToken` can be cancelled (:meth:`JobRunner.cancel`):
a queued one never starts, a running one stops when its work next calls
:meth:`CancelToken.check` (cooperative; the work decides where that is safe).

:meth:`JobRunner.remove` takes a job out of the list and the store, whatever its state:
a finished one is just forgotten, an active one is stopped at once (its task is
cancelled as on a shutdown, its token is set for work running in threads) and never
saved again.

An ``after_job`` hook runs once a started job has ended (done, failed or cancelled),
before the next job of the queue starts; the thumbnail viewer analyses the tables the
job changed there. Its errors are logged and never change the job.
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
    CANCELLED = "cancelled"


ACTIVE = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})


def _now() -> datetime:
    return datetime.now(UTC)


def jsonable(value: Any) -> Any:
    """Convert results/progress (dataclasses, pydantic models, paths …) to JSON data."""
    return to_jsonable_python(value)


class JobCancelledError(Exception):
    """Raised by :meth:`CancelToken.check` once the job was cancelled."""


class JobsStuckError(TimeoutError):
    """Jobs did not finish within the time :meth:`JobRunner.wait_idle` was given."""

    def __init__(self, active: str, timeout: float | None) -> None:
        """Name the ``timeout`` and describe the ``active`` jobs."""
        super().__init__(f"jobs still active after {timeout} s:\n{active}")


@dataclass(slots=True)
class CancelToken:
    """Cancellation request of one job, polled by its work (also from worker threads)."""

    requested: bool = False

    def cancel(self) -> None:
        """Ask the job to stop."""
        self.requested = True

    def check(self) -> None:
        """Raise :class:`JobCancelledError` if cancelling was requested."""
        if self.requested:
            raise JobCancelledError("cancelled")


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
    #: set for cancellable jobs (not persisted; a resumer gives a resumed job a new one)
    cancel_token: CancelToken | None = None

    @property
    def cancellable(self) -> bool:
        """Whether :meth:`JobRunner.cancel` can still stop this job."""
        return self.cancel_token is not None and self.status in ACTIVE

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

    async def delete(self, job_ids: Iterable[str]) -> None:
        """Remove the jobs ``job_ids`` (unknown ids are ignored)."""
        ...


#: rebuilds the work of an interrupted job (may replace ``job.progress``);
#: ``None`` means the job cannot be resumed and is marked failed
type Resumer = Callable[[Job], Work | None]

#: runs after each started job has ended (see the module docstring)
type AfterJob = Callable[[Job], Awaitable[None]]


class JobRunner:
    """Queue jobs and execute them sequentially in the event loop's background."""

    def __init__(
        self,
        max_history: int = 50,
        store: JobStore | None = None,
        save_interval: float = 2.0,
        after_job: AfterJob | None = None,
    ) -> None:
        """Keep at most ``max_history`` finished jobs in memory; persist via ``store``."""
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()
        #: the task of each job that has not finished yet
        self._task_of: dict[str, asyncio.Task[None]] = {}
        #: removed jobs whose task still ends; they are never saved again
        self._removed: set[str] = set()
        self._lock = asyncio.Lock()
        self._max_history = max_history
        self._store = store
        self._save_interval = save_interval
        self._after_job = after_job

    def submit(
        self,
        kind: str,
        params: dict[str, Any],
        work: Work,
        *,
        progress: Any = None,
        cancel_token: CancelToken | None = None,
    ) -> Job:
        """Register a job and schedule ``work``; its return value becomes the result.

        With ``cancel_token`` (which ``work`` polls) the job can be cancelled.
        """
        job = Job(kind=kind, params=params, progress=progress, cancel_token=cancel_token)
        self._schedule(job, work)
        return job

    def cancel(self, job_id: str) -> bool:
        """Request cancelling a queued or running job; false if that is not possible."""
        job = self._jobs.get(job_id)
        if job is None or not job.cancellable:
            return False
        assert job.cancel_token is not None
        job.cancel_token.cancel()
        log.info("job %s (%s): cancel requested", job.id, job.kind)
        return True

    @property
    def stored(self) -> bool:
        """Whether this runner saves its jobs in a store."""
        return self._store is not None

    async def remove(self, job_id: str) -> Job | None:
        """Take a job out of the list and the store; ``None`` if it is unknown.

        An active job is stopped at once: its task is cancelled, as on a server shutdown
        (what it committed so far stays, an open transaction is rolled back), and its
        cancel token is set, so work it runs in threads stops at its next check (other
        work in a thread or an external process may still finish in the background).
        It is not resumed after a restart.
        """
        job = self._jobs.pop(job_id, None)
        if job is None:
            return None
        if job.status in ACTIVE:
            self._removed.add(job.id)
            task = self._task_of.get(job.id)
            if job.cancel_token is not None:
                job.cancel_token.cancel()
            if task is not None:
                task.cancel()
            log.info("job %s (%s) removed while %s", job.id, job.kind, job.status.value)
        else:
            log.info("job %s (%s) removed", job.id, job.kind)
        await self._delete([job.id])
        return job

    async def remove_finished(self) -> int:
        """Forget all finished jobs (memory and store); return how many there were."""
        finished = [j.id for j in self._jobs.values() if j.status not in ACTIVE]
        for job_id in finished:
            del self._jobs[job_id]
        await self._delete(finished)
        return len(finished)

    async def _delete(self, job_ids: list[str]) -> None:
        """Delete ``job_ids`` from the store; problems are logged."""
        if self._store is None or not job_ids:
            return
        try:
            await self._store.delete(job_ids)
        except Exception:
            log.exception("could not delete jobs %s", ", ".join(job_ids))

    def _schedule(self, job: Job, work: Work) -> None:
        self._jobs[job.id] = job
        self._trim()
        task = asyncio.create_task(self._run(job, work))
        self._tasks.add(task)
        self._task_of[job.id] = task

        def done(task: asyncio.Task[None]) -> None:
            self._tasks.discard(task)
            self._task_of.pop(job.id, None)

        task.add_done_callback(done)

    def get(self, job_id: str) -> Job | None:
        """Return a job by id."""
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        """Return all known jobs, newest first."""
        return list(reversed(self._jobs.values()))

    async def _save(self, job: Job) -> None:
        """Persist ``job``; storage problems are logged, never fail the job."""
        if self._store is None or job.id in self._removed:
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
                if job.cancel_token is not None and job.cancel_token.requested:
                    job.status, job.finished_at = JobStatus.CANCELLED, _now()
                    log.info("job %s cancelled before it started", job.id)
                    await self._save(job)
                    return
                job.status, job.started_at = JobStatus.RUNNING, _now()
                log.info("job %s (%s) started: %s", job.id, job.kind, job.params)
                await self._save(job)
                saver = asyncio.create_task(self._save_periodically(job))
                try:
                    job.result = await work()
                except JobCancelledError:
                    job.status = JobStatus.CANCELLED
                    log.info("job %s cancelled", job.id)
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
                await self._run_after_job(job)
        except asyncio.CancelledError:
            if job.id in self._removed:
                job.status, job.finished_at = JobStatus.CANCELLED, _now()
                log.info("job %s stopped", job.id)
            else:
                # Shutdown: keep the job queued/running in the store, so a restart resumes it.
                await asyncio.shield(self._save(job))
            raise
        finally:
            if job.id in self._removed:
                # a save running while it was removed may have written it again
                self._removed.discard(job.id)
                await asyncio.shield(self._delete([job.id]))

    async def _run_after_job(self, job: Job) -> None:
        if self._after_job is None:
            return
        try:
            await self._after_job(job)
        except Exception:
            log.exception("after job %s", job.id)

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

    async def wait_idle(self, timeout: float | None = None) -> None:
        """Wait until every submitted job (including ones queued meanwhile) has finished.

        With ``timeout`` (seconds) a :class:`JobsStuckError` names the jobs still active
        once it has passed, with where their tasks wait; the jobs keep running.
        """
        try:
            async with asyncio.timeout(timeout):
                while self._tasks:
                    await asyncio.wait(list(self._tasks))  # never cancels the jobs
                    await asyncio.sleep(0)  # let the done callbacks of the tasks run
        except TimeoutError as exc:
            raise JobsStuckError(self._describe_active(), timeout) from exc

    def _describe_active(self) -> str:
        """Describe the active jobs and the await chains of their tasks (for :meth:`wait_idle`)."""
        parts = []
        for job_id, task in list(self._task_of.items()):
            job = self._jobs.get(job_id)
            head = f"job {job_id}" if job is None else f"job {job.id} ({job.kind}, {job.status})"
            parts.append(f"{head}:\n{asyncio.format_call_graph(task).rstrip()}")
        return "\n\n".join(parts) or "no job task left"

    async def cancel_all(self) -> None:
        """Cancel running/pending tasks (application shutdown); they stay resumable."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
