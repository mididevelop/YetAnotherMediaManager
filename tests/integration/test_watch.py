"""Folder watch: watched folders are checked for new images, which are imported."""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.watch import new_files
from yamm.apps.thumbnail_viewer.watch_api import run_watcher
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _jpeg(path: Path, *, age: float = 3600) -> Path:
    """Write a small JPEG last changed ``age`` seconds ago."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 10), "blue").save(path)
    then = time.time() - age
    os.utime(path, (then, then))
    return path


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _jpeg(root / "gen" / "a.jpg")
    _jpeg(root / "gen" / "day" / "b.jpg")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=root / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _settled(client: httpx2.AsyncClient) -> dict:
    """Wait for the watch's import to finish and return the watch state."""
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    return (await client.get("/api/catalog/watch")).json()


async def _names(client: httpx2.AsyncClient) -> set[str]:
    page = (await client.get("/api/catalog/images")).json()
    return {i["filename"] for i in page["images"]}


async def test_watching_imports_the_folder_and_later_new_images(
    client: httpx2.AsyncClient,
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    added = await client.post("/api/catalog/watch", json={"folder": str(root / "gen")})
    assert added.status_code == 200, added.text
    assert added.json()["folders"][0]["found"] == 2
    state = await _settled(client)
    assert state["job"]["params"]["watch"] is True
    assert state["job"]["result"]["imported"] == 2
    assert await _names(client) == {"a.jpg", "b.jpg"}

    _jpeg(root / "gen" / "day" / "c.jpg")
    _jpeg(root / "gen" / "fresh.jpg", age=0)  # still being written: next check
    (root / "trash").mkdir()
    _jpeg(root / "trash" / "old.jpg")  # not below the watched folder anyway
    checked = (await client.post("/api/catalog/watch/check")).json()
    assert checked["folders"][0]["found"] == 1
    await _settled(client)
    assert await _names(client) == {"a.jpg", "b.jpg", "c.jpg"}


async def test_removed_images_stay_out(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    await client.post("/api/catalog/watch", json={"folder": str(root / "gen")})
    await _settled(client)
    page = (await client.get("/api/catalog/images")).json()
    a_id = next(i["id"] for i in page["images"] if i["filename"] == "a.jpg")
    removed = await client.post("/api/catalog/images/remove", json={"image_ids": [a_id]})
    assert removed.status_code == 200, removed.text

    checked = (await client.post("/api/catalog/watch/check")).json()
    assert checked["folders"][0]["found"] == 0
    assert await _names(client) == {"b.jpg"}

    # an explicit import brings it back (and forgets the removal)
    started = await client.post("/api/catalog/import/folder", json={"folder": str(root / "gen")})
    assert started.status_code == 202
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    assert await _names(client) == {"a.jpg", "b.jpg"}


async def test_nested_and_unreachable_folders(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    inner = await client.post(
        "/api/catalog/watch", json={"folder": str(root / "gen" / "day"), "recursive": False}
    )
    assert [f["path"] for f in inner.json()["folders"]] == [str(root / "gen" / "day")]
    await _settled(client)

    # a recursive parent replaces the folder below it ...
    outer = (await client.post("/api/catalog/watch", json={"folder": str(root / "gen")})).json()
    assert [f["path"] for f in outer["folders"]] == [str(root / "gen")]
    # ... and covers it from now on
    covered = await client.post("/api/catalog/watch", json={"folder": str(root / "gen" / "day")})
    assert covered.status_code == 409
    await _settled(client)
    assert await _names(client) == {"a.jpg", "b.jpg"}

    gone = root / "gen" / "day"
    for f in gone.iterdir():
        f.unlink()
    gone.rmdir()
    (root / "gen" / "a.jpg").rename(root / "a.jpg")
    (root / "gen").rmdir()
    state = (await client.post("/api/catalog/watch/check")).json()
    assert "not reachable" in state["folders"][0]["error"]

    watch_id = state["folders"][0]["id"]
    assert (await client.delete(f"/api/catalog/watch/{watch_id}")).json()["folders"] == []
    assert (await client.delete(f"/api/catalog/watch/{watch_id}")).status_code == 404
    outside = await client.post("/api/catalog/watch", json={"folder": "/etc"})
    assert outside.status_code == 403


def test_new_files_skips_known_fresh_and_skipped(tmp_path: Path) -> None:
    old = _jpeg(tmp_path / "old.jpg")
    _jpeg(tmp_path / "known.jpg")
    _jpeg(tmp_path / "fresh.jpg", age=0)
    _jpeg(tmp_path / "trash" / "t.jpg")
    known = {str(tmp_path / "known.jpg")}
    assert new_files(tmp_path, known, skip=(tmp_path / "trash",)) == [old]
    assert len(new_files(tmp_path, known, settle=-10)) == 3


async def test_scheduler_checks_at_start(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    state = client.state  # type: ignore[attr-defined]
    await client.post("/api/catalog/watch", json={"folder": str(root / "gen")})
    await _settled(client)
    _jpeg(root / "gen" / "d.jpg")
    state.settings = replace(state.settings, watch_minutes=60)
    task = asyncio.create_task(run_watcher(state))
    try:
        for _ in range(200):
            if "d.jpg" in await _names(client):
                break
            await asyncio.sleep(0.02)
        await state.jobs.wait_idle()
    finally:
        task.cancel()
    assert "d.jpg" in await _names(client)
