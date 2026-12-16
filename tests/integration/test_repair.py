"""Repairing truncated catalog images over the API (``/api/files/repair``)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from ..shared.test_repair import truncated_jpeg
from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    folder = root / "pics"
    folder.mkdir(parents=True)
    truncated_jpeg(folder / "cut.jpg")
    (folder / "cut.jpg.xmp").write_text("<x/>")
    truncated_jpeg(folder / "progressive.jpg", progressive=True)
    Image.new("RGB", (20, 10), "blue").save(folder / "fine.png")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.folder = folder  # type: ignore[attr-defined]
        c.trash = tmp_path / "trash"  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return {i["filename"]: i for i in page["images"]}


async def _import(client: httpx2.AsyncClient) -> dict[str, dict]:
    """Import the folder and request the thumbnails (they mark the truncated files)."""
    folder = str(client.folder)  # type: ignore[attr-defined]
    job = await client.post("/api/catalog/import/folder", json={"folder": folder})
    await _wait(client, job.json())
    for image in (await _images(client)).values():
        await client.get(f"/api/catalog/images/{image['id']}/thumbnail")
    return await _images(client)


async def _repair(client: httpx2.AsyncClient, ids: list[int], mode: str) -> dict:
    response = await client.post("/api/files/repair", json={"image_ids": ids, "mode": mode})
    assert response.status_code == 202, response.text
    return (await _wait(client, response.json()))["result"]


async def test_crop_repairs_in_place_and_trashes_the_old_file(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    cut = images["cut.jpg"]
    assert cut["file_damage"] == "truncated" and images["fine.png"]["file_damage"] is None
    await client.patch("/api/catalog/images", json={"image_ids": [cut["id"]], "rating": 3})
    session.add(
        ImageEmbedding(file_path=str(folder / "cut.jpg"), embedding=[0.1] * 1024, model_name="t")
    )
    await session.commit()

    result = await _repair(client, [cut["id"], images["fine.png"]["id"]], "crop")
    assert (result["repaired"], result["cropped"], result["skipped"]) == (1, 1, 1)
    assert result["failed"] == {} and result["image_ids"] == [cut["id"]]

    after = (await _images(client))["cut.jpg"]
    assert after["id"] == cut["id"] and after["rating"] == 3
    assert after["file_damage"] is None and after["file_error"] is None
    assert after["width"] == 320 and after["height"] < 240
    assert "Repariert am" in after["notes"] and "320 × 240" in after["notes"]
    with Image.open(folder / "cut.jpg") as img:
        img.load()  # strictly: complete now
        assert img.size == (320, after["height"])
    # the sidecar stays with the repaired file, the old file is in the trash
    assert (folder / "cut.jpg.xmp").is_file()
    trashed = [p.name for p in client.trash.rglob("*") if p.is_file()]  # type: ignore[attr-defined]
    assert trashed == ["cut.jpg"]
    assert not list(folder.glob(".*.tmp"))
    # the embedding of the cropped image is computed anew
    assert (await session.scalars(select(ImageEmbedding))).all() == []


async def test_rewrite_and_a_progressive_jpeg(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    progressive = images["progressive.jpg"]
    assert progressive["file_damage"] == "truncated"
    failed = await _repair(client, [progressive["id"]], "crop")
    assert failed["repaired"] == 0 and "nur neu schreiben" in next(iter(failed["failed"].values()))
    assert (await _images(client))["progressive.jpg"]["file_damage"] == "truncated"

    result = await _repair(client, [progressive["id"]], "rewrite")
    assert (result["repaired"], result["cropped"]) == (1, 0)
    after = (await _images(client))["progressive.jpg"]
    assert after["file_damage"] is None and (after["width"], after["height"]) == (320, 240)
    assert "neu geschrieben" in after["notes"]


async def test_repair_is_refused_with_file_protection(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, protect_files=True)
    response = await client.post("/api/files/repair", json={"image_ids": [images["cut.jpg"]["id"]]})
    assert response.status_code == 403
