"""Minimal in-memory background job runner for long, resource-heavy work.

Jobs run strictly one after another (CPU/GPU bound work such as CNN encoding or
upscaling would only slow each other down). State lives in memory and is lost on restart.
"""

import asyncio
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from yamm.shared.logging import get_logger

log = get_logger(__name__)


class JobStatus(StrEnum):
    """Lifecycle state of a job."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


def _now() -> datetime:
    return datetime.now(UTC)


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


class JobRunner:
    """Queue jobs and execute them sequentially in the event loop's background."""

    def __init__(self, max_history: int = 50) -> None:
        """Keep at most ``max_history`` finished jobs in memory."""
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        self._max_history = max_history

    def submit(self, kind: str, params: dict[str, Any], work: Callable[[], Awaitable[Any]]) -> Job:
        """Register a job and schedule ``work``; its return value becomes the result."""
        job = Job(kind=kind, params=params)
        self._jobs[job.id] = job
        self._trim()
        task = asyncio.create_task(self._run(job, work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        """Return a job by id."""
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        """Return all known jobs, newest first."""
        return list(reversed(self._jobs.values()))

    async def _run(self, job: Job, work: Callable[[], Awaitable[Any]]) -> None:
        async with self._lock:
            job.status, job.started_at = JobStatus.RUNNING, _now()
            log.info("job %s (%s) started: %s", job.id, job.kind, job.params)
            try:
                job.result = await work()
            except Exception as exc:
                job.status, job.error = JobStatus.FAILED, f"{type(exc).__name__}: {exc}"
                log.exception("job %s failed", job.id)
            else:
                job.status = JobStatus.DONE
                log.info("job %s done", job.id)
            finally:
                job.finished_at = _now()

    def _trim(self) -> None:
        finished = [j.id for j in self._jobs.values() if j.finished_at is not None]
        for job_id in finished[: max(0, len(self._jobs) - self._max_history)]:
            del self._jobs[job_id]

    async def cancel_all(self) -> None:
        """Cancel running/pending tasks (application shutdown)."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
