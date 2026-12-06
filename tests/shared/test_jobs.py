import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

import pytest

from yamm.shared.jobs import CancelToken, Job, JobRunner, JobsStuckError, JobStatus


async def test_jobs_run_sequentially_and_capture_errors() -> None:
    runner = JobRunner()
    active = 0
    peak = 0

    async def work() -> int:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return 42

    async def boom() -> None:
        raise ValueError("kaputt")

    jobs = [runner.submit("ok", {}, work), runner.submit("ok", {}, work)]
    failed = runner.submit("bad", {}, boom)
    while any(j.finished_at is None for j in [*jobs, failed]):
        await asyncio.sleep(0.005)

    assert peak == 1
    assert [j.result for j in jobs] == [42, 42]
    assert failed.status is JobStatus.FAILED and failed.error == "ValueError: kaputt"
    assert runner.list()[0] is failed


@dataclass(slots=True)
class Progress:
    done: int = 0


class MemoryStore:
    """Keeps JSON snapshots like the SQL store does."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.saves: list[tuple[str, str, object]] = []

    async def save(self, job: Job) -> None:
        progress, result = job.snapshot()
        self.saves.append((job.id, job.status.value, progress))
        self.rows[job.id] = {
            "kind": job.kind,
            "params": job.params,
            "id": job.id,
            "status": job.status,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "error": job.error,
            "result": result,
            "progress": progress,
        }

    async def load(self, kinds: Iterable[str], limit: int) -> list[Job]:
        jobs = [Job(**row) for row in self.rows.values() if row["kind"] in set(kinds)]
        return sorted(jobs, key=lambda j: j.created_at)[-limit:]

    async def delete(self, job_ids: Iterable[str]) -> None:
        for job_id in job_ids:
            self.rows.pop(job_id, None)


async def _until(predicate: Callable[[], bool]) -> None:
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition not reached")


async def test_jobs_are_saved_with_progress_snapshots() -> None:
    store = MemoryStore()
    runner = JobRunner(store=store, save_interval=0.01)
    progress = Progress()

    async def work() -> dict[str, int]:
        for _ in range(5):
            progress.done += 1
            await asyncio.sleep(0.01)
        return {"n": progress.done}

    job = runner.submit("count", {"x": 1}, work, progress=progress)
    await _until(lambda: job.finished_at is not None)

    statuses = [status for _, status, _ in store.saves]
    assert statuses[:2] == ["queued", "running"] and statuses[-1] == "done"
    assert any(0 < p["done"] < 5 for _, _, p in store.saves)  # saved while running
    row = store.rows[job.id]
    assert (row["progress"], row["result"]) == ({"done": 5}, {"n": 5})


async def test_shutdown_keeps_jobs_resumable_and_restore_resumes_them() -> None:
    store = MemoryStore()
    runner = JobRunner(store=store)
    started = asyncio.Event()

    async def forever() -> None:
        started.set()
        await asyncio.sleep(3600)

    async def quick() -> str:
        return "ok"

    finished = runner.submit("other", {}, quick)
    await _until(lambda: finished.finished_at is not None)
    running = runner.submit("work", {"n": 1}, forever, progress=Progress(2))
    queued = runner.submit("work", {"n": 2}, forever)
    lost = runner.submit("legacy", {}, forever)
    await started.wait()
    await runner.cancel_all()  # server shutdown
    assert [store.rows[j.id]["status"] for j in (running, queued, lost)] == [
        "running",
        "queued",
        "queued",
    ]
    assert store.rows[running.id]["progress"] == {"done": 2}

    restarted = JobRunner(store=store)
    seen: list[tuple[int, object]] = []

    def resume(job: Job) -> Callable[[], Awaitable[str]]:
        seen.append((job.params["n"], job.progress))

        async def work() -> str:
            return f"resumed {job.params['n']}"

        return work

    count = await restarted.restore({"work": resume, "other": resume, "legacy": lambda job: None})
    assert count == 2
    assert seen == [(1, {"done": 2}), (2, None)]  # oldest first, with stored progress
    await _until(lambda: all(j.finished_at for j in restarted.list()))

    by_id = {j.id: j for j in restarted.list()}
    assert by_id[running.id].result == "resumed 1"
    assert by_id[queued.id].status is JobStatus.DONE
    assert by_id[finished.id].result == "ok"  # history survives, not rerun
    assert by_id[lost.id].status is JobStatus.FAILED
    assert by_id[lost.id].error == "interrupted by a server restart"
    assert store.rows[running.id]["status"] == "done"


async def test_storage_errors_do_not_fail_jobs() -> None:
    class Broken(MemoryStore):
        async def save(self, job: Job) -> None:
            raise OSError("db down")

    runner = JobRunner(store=Broken())

    async def work() -> int:
        return 1

    job = runner.submit("x", {}, work)
    await _until(lambda: job.finished_at is not None)
    assert job.status is JobStatus.DONE


async def test_wait_idle_includes_jobs_queued_meanwhile() -> None:
    runner = JobRunner()
    done: list[str] = []

    async def second() -> None:
        await asyncio.sleep(0.01)
        done.append("second")

    async def first() -> None:
        await asyncio.sleep(0.01)
        runner.submit("follow-up", {}, second)  # like an import queueing the check
        done.append("first")

    runner.submit("import", {}, first)
    await runner.wait_idle()
    assert done == ["first", "second"]
    await runner.wait_idle()  # nothing left: returns at once


async def test_wait_idle_names_the_jobs_that_do_not_end() -> None:
    runner = JobRunner()
    release = asyncio.Event()

    async def stuck() -> None:
        await release.wait()

    job = runner.submit("hanging", {}, stuck)
    with pytest.raises(JobsStuckError) as caught:
        await runner.wait_idle(timeout=0.05)
    message = str(caught.value)
    assert f"job {job.id} (hanging, running)" in message
    assert "<locals>.stuck()" in message  # where the task waits
    assert job.status is JobStatus.RUNNING  # the job is left alone
    release.set()
    await runner.wait_idle(timeout=1)
    assert job.status is JobStatus.DONE


async def test_cancel_queued_and_running_jobs() -> None:
    runner = JobRunner()
    started = asyncio.Event()

    async def long(token: CancelToken) -> str:
        started.set()
        for _ in range(500):
            token.check()  # cooperative: the work decides where to stop
            await asyncio.sleep(0.005)
        return "finished"

    running_token, queued_token = CancelToken(), CancelToken()
    running = runner.submit("scan", {}, lambda: long(running_token), cancel_token=running_token)
    queued = runner.submit("scan", {}, lambda: long(queued_token), cancel_token=queued_token)
    plain = runner.submit("other", {}, lambda: asyncio.sleep(0))
    await started.wait()
    assert running.cancellable and not plain.cancellable
    assert runner.cancel(queued.id) and runner.cancel(running.id)
    assert not runner.cancel(plain.id) and not runner.cancel("unknown")
    await runner.wait_idle()

    assert running.status is JobStatus.CANCELLED and running.result is None
    assert queued.status is JobStatus.CANCELLED and queued.started_at is None
    assert plain.status is JobStatus.DONE
    assert not runner.cancel(running.id)  # finished: nothing left to cancel


async def test_remove_finished_queued_and_running_jobs() -> None:
    store = MemoryStore()
    runner = JobRunner(store=store, save_interval=0.005)
    started = asyncio.Event()
    stopped: list[str] = []

    async def cooperative(token: CancelToken) -> str:
        started.set()
        for _ in range(500):
            token.check()
            await asyncio.sleep(0.005)
        return "finished"

    async def stubborn() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stopped.append("stubborn")
            raise

    done = runner.submit("quick", {}, lambda: asyncio.sleep(0))
    await runner.wait_idle()
    token = CancelToken()
    running = runner.submit("scan", {}, lambda: cooperative(token), cancel_token=token)
    queued = runner.submit("scan", {}, stubborn)
    await started.wait()
    await asyncio.sleep(0.02)  # a few progress saves
    assert {done.id, running.id, queued.id} <= store.rows.keys()

    assert await runner.remove(done.id) is done
    assert await runner.remove(queued.id) is queued
    assert await runner.remove(running.id) is running
    assert await runner.remove("unknown") is None
    assert runner.list() == [] and store.rows == {}
    await runner.wait_idle()
    assert running.status is JobStatus.CANCELLED and token.requested
    assert queued.started_at is None and stopped == []
    assert store.rows == {}  # never saved again

    hard = runner.submit("stuck", {}, stubborn)
    await _until(lambda: hard.status is JobStatus.RUNNING)
    await runner.remove(hard.id)
    await runner.wait_idle()
    assert stopped == ["stubborn"] and store.rows == {} and runner.list() == []
    assert hard.status is JobStatus.CANCELLED

    # a cancellable job that does not get to its next check is stopped at once too
    deaf_token = CancelToken()
    deaf = runner.submit("walk", {}, stubborn, cancel_token=deaf_token)
    await _until(lambda: deaf.status is JobStatus.RUNNING)
    await runner.remove(deaf.id)
    await runner.wait_idle()
    assert stopped == ["stubborn", "stubborn"] and deaf_token.requested
    assert store.rows == {}
    # the queue goes on afterwards
    after = runner.submit("quick", {}, lambda: asyncio.sleep(0))
    await runner.wait_idle()
    assert after.status is JobStatus.DONE and after.id in store.rows


async def test_remove_finished_keeps_active_jobs() -> None:
    store = MemoryStore()
    runner = JobRunner(store=store)
    release = asyncio.Event()
    first = runner.submit("quick", {}, lambda: asyncio.sleep(0))
    second = runner.submit("quick", {}, lambda: asyncio.sleep(0))
    await runner.wait_idle()
    blocked = runner.submit("wait", {}, release.wait)
    await _until(lambda: blocked.status is JobStatus.RUNNING)

    assert await runner.remove_finished() == 2
    assert runner.list() == [blocked] and set(store.rows) == {blocked.id}
    assert first.id not in store.rows and second.id not in store.rows
    release.set()
    await runner.wait_idle()


async def test_after_job_runs_after_every_started_job_before_the_next() -> None:
    events: list[str] = []

    async def after(job: Job) -> None:
        events.append(f"after {job.kind} {job.status.value}")
        if job.kind == "bad":
            raise RuntimeError("hook kaputt")

    runner = JobRunner(after_job=after)

    def work(name: str) -> Callable[[], Awaitable[None]]:
        async def run() -> None:
            events.append(f"run {name}")

        return run

    async def boom() -> None:
        raise ValueError("kaputt")

    token = CancelToken()
    token.cancel()
    skipped = runner.submit("skipped", {}, work("skipped"), cancel_token=token)
    ok = runner.submit("ok", {}, work("ok"))
    bad = runner.submit("bad", {}, boom)
    last = runner.submit("last", {}, work("last"))
    await runner.wait_idle()

    assert events == [
        "run ok",
        "after ok done",
        "after bad failed",
        "run last",
        "after last done",
    ]
    assert skipped.status is JobStatus.CANCELLED
    assert (ok.status, bad.status, last.status) == (
        JobStatus.DONE,
        JobStatus.FAILED,
        JobStatus.DONE,
    )
