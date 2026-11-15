"""``/api/jobs``: all queues in one list, queue places, cancelling."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import func, select

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import manage_api
from yamm.apps.thumbnail_viewer.folder_import import import_folder
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.jobs import CancelToken, Job, JobCancelledError, JobStatus

from .catalog_data import clear_catalog


@dataclass(slots=True)
class _Progress:
    total: int = 10
    done: int = 0
    current: str | None = None


@pytest.fixture
async def client(
    test_database: DatabaseSettings, tmp_path: Path
) -> AsyncIterator[httpx2.AsyncClient]:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
        for runner in app.state.yamm.context.runners:
            await runner.cancel_all()
    await app.state.yamm.context.engine.dispose()


async def test_lists_active_jobs_with_progress_and_queue_places(
    client: httpx2.AsyncClient,
) -> None:
    state = client.state  # type: ignore[attr-defined]
    release = asyncio.Event()
    progress = _Progress(done=3, current="/m/a.jpg")

    async def blocked() -> _Progress:
        await release.wait()
        return progress

    async def quick() -> dict[str, int]:
        return {"total": 1, "done": 1}

    running = state.playback_jobs.submit("playback", {}, blocked, progress=progress)
    token = CancelToken()
    waiting = state.playback_jobs.submit("playback", {"n": 2}, quick, cancel_token=token)
    finished = state.gifjoin_jobs.submit("gifjoin", {}, quick)
    await state.gifjoin_jobs.wait_idle()
    for _ in range(100):
        if running.started_at:
            break
        await asyncio.sleep(0.01)

    answer = (await client.get("/api/jobs")).json()
    active = {j["id"]: j for j in answer["active"]}
    first = active[running.id]
    assert first["queue"] == "Videos" and first["status"] == "running"
    assert (first["done"], first["total"], first["fraction"]) == (3, 10, 0.3)
    assert first["current"] == "/m/a.jpg" and first["seconds"] >= 0
    assert first["position"] is None and not first["cancellable"]
    second = active[waiting.id]
    assert second["status"] == "queued" and second["position"] == 1 and second["cancellable"]
    done = {j["id"]: j for j in answer["finished"]}
    assert done[finished.id]["queue"] == "GIFs" and done[finished.id]["fraction"] == 1.0

    cancelled = await client.post(f"/api/jobs/{waiting.id}/cancel")
    assert cancelled.status_code == 200
    assert (await client.post(f"/api/jobs/{running.id}/cancel")).status_code == 409
    assert (await client.post("/api/jobs/nope/cancel")).status_code == 404
    release.set()
    await state.playback_jobs.wait_idle()
    assert waiting.status == "cancelled"
    answer = (await client.get("/api/jobs", params={"finished": 1})).json()
    assert answer["active"] == [] and len(answer["finished"]) == 1


async def test_a_queued_folder_import_can_be_cancelled(
    client: httpx2.AsyncClient, tmp_path: Path
) -> None:
    state = client.state  # type: ignore[attr-defined]
    folder = tmp_path / "pics"
    folder.mkdir()
    Image.new("RGB", (4, 4), "red").save(folder / "a.png")
    release = asyncio.Event()

    async def blocked() -> None:
        await release.wait()

    state.jobs.submit("blocker", {}, blocked)
    started = await client.post(
        "/api/catalog/import/folder", json={"folder": str(folder), "recursive": True}
    )
    job_id = started.json()["id"]
    listed = {j["id"]: j for j in (await client.get("/api/jobs")).json()["active"]}
    assert listed[job_id]["cancellable"] and listed[job_id]["kind"] == "folder-import"
    assert (await client.post(f"/api/jobs/{job_id}/cancel")).status_code == 200
    release.set()
    await state.jobs.wait_idle()
    job = (await client.get(f"/api/catalog/jobs/{job_id}")).json()
    assert job["status"] == "cancelled"


async def test_a_running_folder_import_stops_between_chunks(
    test_database: DatabaseSettings, tmp_path: Path
) -> None:
    folder = tmp_path / "pics"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        Image.new("RGB", (4, 4), "red").save(folder / name)
    engine = create_engine(test_database)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            await clear_catalog(session)
        token = CancelToken()
        token.cancel()
        with pytest.raises(JobCancelledError):
            await import_folder(factory, folder, cancel=token)
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(CatalogImage)) == 0
    finally:
        await engine.dispose()


async def test_resumed_catalog_jobs_are_cancellable(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    resumers = manage_api.resumers(state)
    for kind in ("folder-import", "prompt-import", "maintenance", "xmp-export"):
        params = {
            "folder-import": {"folder": "/x", "recursive": True},
            "prompt-import": {"folder": None, "recursive": True},
            "maintenance": {"thumbnails": False},
            "xmp-export": {"image_ids": [1]},
        }[kind]
        job = Job(kind, params, status=JobStatus.RUNNING)
        assert resumers[kind](job) is not None and job.cancel_token is not None, kind
    darktable = Job("darktable-import", {}, status=JobStatus.RUNNING)
    assert resumers["darktable-import"](darktable) is not None
    assert darktable.progress is not None
