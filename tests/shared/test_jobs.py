import asyncio

from yamm.shared.jobs import JobRunner, JobStatus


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
