"""Jobs survive a restart: stored in ``jobs`` and resumed when the app starts."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import delete

from tests.fakes import write_fake_upscayl
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.maintenance import MaintenanceProgress
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import ItemStatus, UpscalerSettings, plan_batch
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.job_store import JobRecord, SqlJobStore
from yamm.shared.jobs import Job, JobStatus


@pytest.fixture
async def store(test_database: DatabaseSettings) -> AsyncIterator[SqlJobStore]:
    engine = create_engine(test_database)
    async with engine.begin() as conn:
        await conn.execute(delete(JobRecord))  # only jobs of this test may be resumed
    yield SqlJobStore(create_session_factory(engine), "thumbnail_viewer")
    await engine.dispose()


async def test_store_round_trip(store: SqlJobStore) -> None:
    job = Job("maintenance", {"thumbnails": True}, progress=MaintenanceProgress(total=3))
    await store.save(job)
    job.status, job.result = JobStatus.DONE, {"ok": True}
    await store.save(job)

    (loaded,) = await store.load(["maintenance"], 10)
    assert (loaded.id, loaded.status, loaded.result) == (job.id, JobStatus.DONE, {"ok": True})
    assert loaded.progress["total"] == 3
    assert loaded.created_at == job.created_at
    assert await store.load(["upscale"], 10) == []


async def test_interrupted_upscale_resumes_after_restart(
    store: SqlJobStore, test_database: DatabaseSettings, tmp_path: Path
) -> None:
    pics = tmp_path / "pics"
    pics.mkdir()
    for name in ("a.png", "b.png"):
        Image.new("RGB", (10, 8), "red").save(pics / name)
    upscaler = UpscalerSettings(
        section={"Binary": str(write_fake_upscayl(tmp_path)), "Scale": "2"},
        output_dir=tmp_path / "out",
    )
    # state at the last shutdown: a.png finished, b.png was being upscaled
    batch = plan_batch([pics / "a.png", pics / "b.png"], upscaler)
    done, running = batch.items
    done.status, running.status = ItemStatus.DONE, ItemStatus.RUNNING
    upscaler.output_dir.mkdir()
    Image.new("RGB", (1, 1)).save(done.output_path)  # marker: must not be redone
    params = {"images": 2, "model": "upscayl-standard-4x", "scale": 2, "output_dir": "x"}
    interrupted = Job("upscale", params, status=JobStatus.RUNNING, progress=batch)
    await store.save(interrupted)
    history = Job(
        "maintenance",
        {"thumbnails": True},
        status=JobStatus.DONE,
        progress=MaintenanceProgress(total=7, checked=7, missing=2),
    )
    history.finished_at = history.created_at
    await store.save(history)

    app = create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(pics,),
            cache_dir=tmp_path / "cache",
            upscaler=upscaler,
        )
    )
    transport = httpx2.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=transport, base_url="http://t") as client,
    ):
        for _ in range(300):
            job = (await client.get(f"/api/upscale/{interrupted.id}")).json()
            if job["status"] == "done":
                break
            await asyncio.sleep(0.02)
        assert job["status"] == "done", job
        assert (job["done"], job["finished"], job["current"]) == (2, 2, None)

        maintenance = (await client.get("/api/catalog/maintenance")).json()
        assert (maintenance["id"], maintenance["checked"], maintenance["missing"]) == (
            history.id,
            7,
            2,
        )

    with Image.open(done.output_path) as img:
        assert img.size == (1, 1)  # not upscaled again
    with Image.open(running.output_path) as img:
        assert img.size == (20, 16)
    (stored,) = await store.load(["upscale"], 10)
    assert stored.status is JobStatus.DONE
