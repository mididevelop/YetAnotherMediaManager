"""Dates for every image: EXIF, prompt creation date or file time, and the date filter."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog

PROMPT_MS = 1766015762937  # 2025-12-17 23:56:02.937 UTC
FILE_TIME = datetime(2023, 3, 4, 5, 6, 7)


def _local(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC).astimezone().replace(tzinfo=None)


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _write_folder(folder: Path) -> None:
    folder.mkdir(parents=True)
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = "2024:05:06 07:08:09"
    Image.new("RGB", (20, 10)).save(folder / "photo.jpg", exif=exif)
    for name in ("gen.png", "plain.png"):
        Image.new("RGB", (20, 10)).save(folder / name)
        os.utime(folder / name, (FILE_TIME.timestamp(), FILE_TIME.timestamp()))
    # a prompt for the generated image, and one for the photo (its EXIF date wins)
    for key in ("gen", "photo"):
        (folder / f"{key}.info.json").write_text(
            json.dumps({"meta": {"id": key, "date": PROMPT_MS}, "info": {"prompt": key}})
        )


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _write_folder(root / "gen")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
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
        c.app = app  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _import(client: httpx2.AsyncClient) -> dict:
    folder = str(client.root / "gen")  # type: ignore[attr-defined]
    job = await client.post("/api/catalog/import/folder", json={"folder": folder})
    return await _wait(client, job.json())


async def _dates(client: httpx2.AsyncClient, **params: object) -> dict[str, tuple[str, str]]:
    page = (await client.get("/api/catalog/images", params=params)).json()
    return {i["filename"]: (i["taken_at"], i["taken_source"]) for i in page["images"]}


async def test_exif_beats_prompt_beats_file_time(client: httpx2.AsyncClient) -> None:
    await _import(client)
    assert await _dates(client) == {
        "photo.jpg": ("2024-05-06T07:08:09", "exif"),
        "gen.png": (_local(PROMPT_MS).isoformat(), "prompt"),
        "plain.png": (FILE_TIME.isoformat(), "file"),
    }

    # a changed prompt date follows on the next prompt import
    sidecar = client.root / "gen" / "gen.info.json"  # type: ignore[attr-defined]
    later = PROMPT_MS + 86_400_000
    sidecar.write_text(json.dumps({"meta": {"id": "gen", "date": later}, "info": {"prompt": "x"}}))
    job = await client.post("/api/catalog/import/prompts", json={})
    assert (await _wait(client, job.json()))["result"]["dated"] == 1
    assert (await _dates(client))["gen.png"] == (_local(later).isoformat(), "prompt")


async def test_maintenance_dates_images_without_a_date(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    await _import(client)
    # the check queued by the import must not be the one that answers below
    await client.app.state.yamm.jobs.wait_idle()  # type: ignore[attr-defined]
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.filename.in_(["plain.png", "photo.jpg"]))
        .values(taken_at=None, taken_source=None)
    )
    job = (await client.post("/api/catalog/maintenance", json={"thumbnails": False})).json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/maintenance/{job['id']}")).json()
        if job["status"] == "done":
            break
        await asyncio.sleep(0.02)
    assert job["dated"] == 2
    dates = await _dates(client)
    assert dates["plain.png"] == (FILE_TIME.isoformat(), "file")
    assert dates["photo.jpg"][1] == "file"  # its EXIF is only read on import


async def test_date_filter_includes_both_days(client: httpx2.AsyncClient) -> None:
    await _import(client)
    assert set(await _dates(client, taken_from="2024-05-06T00:00:00")) == {
        "photo.jpg",
        "gen.png",
    }
    assert set(await _dates(client, taken_to="2024-05-07T00:00:00")) == {
        "photo.jpg",
        "plain.png",
    }
    window = {"taken_from": "2024-05-06T00:00:00", "taken_to": "2024-05-07T00:00:00"}
    assert set(await _dates(client, **window)) == {"photo.jpg"}
    exported = (
        await client.post(
            "/api/catalog/export/json",
            json={
                "filter": {"taken_from": "2023-03-04T00:00:00", "taken_to": "2023-03-05T00:00:00"}
            },
        )
    ).json()
    assert [i["filename"] for i in exported["images"]] == ["plain.png"]
