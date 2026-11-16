"""All background jobs of the active catalog in one list (``/api/jobs``).

Every queue (catalog jobs, upscaling, video copies, GIF joins, analyses, the image
model, and the server's database maintenance of all catalogs) keeps its own jobs and
endpoints; this overview lists them together, newest first, with a summary of their
progress in a common shape: ``done`` of ``total``, the ``fraction``, the file or step
being worked on and the remaining time where the job knows it. Queued jobs tell their
place in their queue. Cancellable jobs can be cancelled here too, any job can be removed
from the list (and the database; an active one is stopped as well) and the history of
finished jobs can be cleared.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from yamm.apps.thumbnail_viewer.deps import StateDep
from yamm.shared.jobs import ACTIVE, Job, JobStatus

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

#: progress counters that say how much is done, best first (the first one present counts)
_DONE_KEYS = ("done", "checked", "processed", "written", "encoded", "folders_done")
#: upscale items that are finished one way or another
_ITEM_FINISHED = frozenset({"done", "skipped", "failed"})


@dataclass(frozen=True, slots=True)
class Summary:
    """Progress of a job in a common shape (every field may be unknown)."""

    done: int | None = None
    total: int | None = None
    fraction: float | None = None
    #: the file (or image) being worked on
    current: str | None = None
    #: the job's own step name (``encode``, ``snapshot``, ``transcode`` …)
    phase: str | None = None
    eta_seconds: float | None = None


def _number(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _items(items: list[Any]) -> tuple[int, int, str | None]:
    """Finished and total items of an upscale batch and the input being upscaled."""
    done, current = 0, None
    for item in items:
        state = item.get("status") if isinstance(item, dict) else None
        if state in _ITEM_FINISHED:
            done += 1
        elif state == "running":
            command = item.get("command") or {}
            current = command.get("input_path") if isinstance(command, dict) else None
    return done, len(items), current


def summarise(progress: Any) -> Summary:
    """Read the progress snapshot of any job kind into a :class:`Summary`."""
    if not isinstance(progress, dict):
        return Summary()
    p: dict[str, Any] = progress
    current = p.get("current") if isinstance(p.get("current"), str) else None
    phase = next((p[k] for k in ("phase", "step", "plan") if isinstance(p.get(k), str)), None)
    eta = p.get("eta_seconds")
    eta = float(eta) if isinstance(eta, int | float) and not isinstance(eta, bool) else None
    done = total = None
    if isinstance(p.get("items"), list):  # upscale batch
        done, total, running = _items(p["items"])
        current = current or running
    elif isinstance(p.get("image_ids"), list):  # captions, tag proposals
        done, total = _number(p.get("processed")), len(p["image_ids"])
    elif _number(p.get("to_encode")):  # duplicate / content analysis
        done, total = _number(p.get("encoded")), _number(p.get("to_encode"))
    elif _number(p.get("folders")):  # prompt import
        done, total = _number(p.get("folders_done")), _number(p.get("folders"))
    else:
        total = _number(p.get("total"))
        done = next((n for k in _DONE_KEYS if (n := _number(p.get(k))) is not None), None)
    fraction = p.get("fraction")
    if not isinstance(fraction, int | float) or isinstance(fraction, bool):
        fraction = done / total if done is not None and total else None
    if fraction is not None:
        fraction = min(max(float(fraction), 0.0), 1.0)
    return Summary(done, total, fraction, current, phase, eta)


class JobDetailOut(BaseModel):
    """A job of any queue with its raw progress/result and a summary of its progress."""

    id: str
    kind: str
    queue: str
    status: JobStatus
    params: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    #: seconds since it started (until it finished)
    seconds: float | None
    #: queued jobs: how many jobs of its queue come first (the running one included)
    position: int | None
    cancellable: bool
    done: int | None
    total: int | None
    fraction: float | None
    current: str | None
    phase: str | None
    eta_seconds: float | None
    progress: Any
    result: Any


class RemovedOut(BaseModel):
    """How many finished jobs were deleted."""

    removed: int


class JobsOut(BaseModel):
    """Active jobs (oldest first, as they run) and the newest finished ones."""

    active: list[JobDetailOut]
    finished: list[JobDetailOut]


def _seconds(job: Job, now: datetime) -> float | None:
    if job.started_at is None:
        return None
    return ((job.finished_at or now) - job.started_at).total_seconds()


def job_detail(job: Job, queue: str, now: datetime, position: int | None = None) -> JobDetailOut:
    """Return ``job`` with the summary of its progress (or its result once finished)."""
    progress, result = job.snapshot()
    summary = summarise(progress if progress is not None else result)
    return JobDetailOut(
        id=job.id,
        kind=job.kind,
        queue=queue,
        status=job.status,
        params=job.params,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        seconds=_seconds(job, now),
        position=position,
        cancellable=job.cancellable,
        done=summary.done,
        total=summary.total,
        fraction=summary.fraction,
        current=summary.current,
        phase=summary.phase,
        eta_seconds=summary.eta_seconds,
        progress=progress,
        result=result,
    )


@router.get("")
async def jobs(state: StateDep, finished: int = 20) -> JobsOut:
    """Return the active jobs of all queues and the ``finished`` newest finished ones."""
    now = datetime.now(UTC)
    active: list[JobDetailOut] = []
    done: list[JobDetailOut] = []
    for queue, runner in state.queues:
        waiting = [j for j in reversed(runner.list()) if j.status in ACTIVE]
        running = sum(1 for j in waiting if j.status == JobStatus.RUNNING)
        place = 0
        for job in waiting:
            position = None
            if job.status == JobStatus.QUEUED:
                position, place = running + place, place + 1
            active.append(job_detail(job, queue, now, position))
        done += [job_detail(j, queue, now) for j in runner.list() if j.status not in ACTIVE]
    active.sort(key=lambda j: j.created_at)
    done.sort(key=lambda j: j.finished_at or j.created_at, reverse=True)
    return JobsOut(active=active, finished=done[: max(finished, 0)])


@router.post("/{job_id}/cancel")
async def cancel(job_id: str, state: StateDep) -> JobDetailOut:
    """Cancel a queued or running job of any queue (only jobs that allow it)."""
    for queue, runner in state.queues:
        if (job := runner.get(job_id)) is not None:
            if not runner.cancel(job_id):
                raise HTTPException(status.HTTP_409_CONFLICT, "this job cannot be cancelled")
            return job_detail(job, queue, datetime.now(UTC))
    raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(job_id: str, state: StateDep) -> None:
    """Remove a job of any queue from the list and the database.

    A queued or running job is stopped as well (cooperatively when it can be cancelled,
    otherwise at once) and not resumed after a restart.
    """
    for _, runner in state.queues:
        if await runner.remove(job_id) is not None:
            return
    raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")


@router.delete("")
async def clear(state: StateDep) -> RemovedOut:
    """Delete all finished jobs of every queue (also older ones only in the database)."""
    removed = await state.context.job_store.delete_finished()
    for _, runner in state.queues:
        forgotten = await runner.remove_finished()
        if not runner.stored:  # its jobs were never in the database
            removed += forgotten
    return RemovedOut(removed=removed)
