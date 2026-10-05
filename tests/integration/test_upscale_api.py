"""Upscale queue of the thumbnail viewer with a fake ``upscayl-bin``."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import write_fake_upscayl
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.sync import DarktableData, sync_catalog
from yamm.apps.upscaler import UpscalerSettings
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.database import DatabaseSettings, create_engine

from .conftest import URL
from .test_catalog import _img


@pytest.fixture
async def client(session: AsyncSession, tmp_path: Path) -> AsyncIterator[httpx2.AsyncClient]:
    pics = tmp_path / "pics"
    pics.mkdir()
    for n in (1, 2):
        Image.new("RGB", (40, 30), "red").save(pics / f"img{n}.jpg")
    Image.new("RGB", (10, 10), "red").save(pics / "broken.png")
    await sync_catalog(session, DarktableData(images=[], tags=[], image_tags=[]))
    await sync_catalog(session, DarktableData([_img(1, str(pics)), _img(2, str(pics))], [], []))
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "upscayl-standard-4x.param").touch()
    (tmp_path / "models" / "fast.param").touch()
    settings = ThumbnailViewerSettings(
        roots=(pics,),
        cache_dir=tmp_path / "cache",
        upscaler=UpscalerSettings(
            section={
                "Binary": str(write_fake_upscayl(tmp_path)),
                "ModelsDir": str(tmp_path / "models"),
            },
            output_dir=tmp_path / "upscaled",
        ),
    )
    app = create_app(settings)

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        c.pics = pics  # type: ignore[attr-defined]
        c.out = tmp_path / "upscaled"  # type: ignore[attr-defined]
        yield c
    # jobs record results in their own committed transactions: remove them again
    engine = create_engine(DatabaseSettings(url=URL))
    async with engine.begin() as conn:
        await conn.execute(
            delete(UpscaleResult).where(UpscaleResult.output_path.startswith(str(tmp_path)))
        )
    await engine.dispose()


async def _wait(client: httpx2.AsyncClient, job_id: str) -> dict:
    for _ in range(300):
        job = (await client.get(f"/api/upscale/{job_id}")).json()
        if job["status"] in {"done", "failed"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("upscale job did not finish")


async def test_options(client: httpx2.AsyncClient) -> None:
    options = (await client.get("/api/upscale/options")).json()
    assert options["available"] is True
    assert options["models"] == ["fast", "upscayl-standard-4x"]
    assert (options["model"], options["scale"], options["scales"]) == (
        "upscayl-standard-4x",
        4,
        [2, 3, 4],
    )


async def test_upscale_catalog_images_and_paths(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    out: Path = client.out  # type: ignore[attr-defined]
    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]

    started = await client.post(
        "/api/upscale",
        json={"image_ids": ids, "paths": [str(pics / "broken.png")], "scale": 2},
    )
    assert started.status_code == 202, started.text
    assert (started.json()["total"], started.json()["scale"]) == (3, 2)

    job = await _wait(client, started.json()["id"])
    assert job["status"] == "done"  # failed images do not fail the whole job
    assert (job["done"], job["failed"], job["finished"], job["current"]) == (2, 1, 3, None)
    assert sorted(p.name for p in out.iterdir()) == ["img1_x2.png", "img2_x2.png"]
    failed = next(i for i in job["items"] if i["status"] == "failed")
    assert failed["error"] == "decode image failed"

    # the output folder is browsable through the media API
    listed = (await client.get("/api/images", params={"path": str(out)})).json()
    assert len(listed) == 2

    # the sources are marked and link to their results
    page = (await client.get("/api/catalog/images", params={"order": "name"})).json()
    marks = {i["filename"]: i["upscales"] for i in page["images"]}
    assert [u["name"] for u in marks["img1.jpg"]] == ["img1_x2.png"]
    upscale = marks["img1.jpg"][0]
    assert (upscale["scale"], upscale["model"]) == (2, "upscayl-standard-4x")
    file = await client.get(upscale["url"])
    assert file.status_code == 200 and file.headers["content-type"] == "image/png"
    by_id = (await client.get("/api/upscale/images", params={"ids": ids})).json()
    assert sorted(len(v) for v in by_id.values()) == [1, 1]

    (out / "img1_x2.png").unlink()  # deleted results are no longer linked
    by_id = (await client.get("/api/upscale/images", params={"ids": ids})).json()
    assert sorted(len(v) for v in by_id.values()) == [0, 1]
    assert (await client.get("/api/upscale/results/999999999/file")).status_code == 404

    again = await client.post("/api/upscale", json={"image_ids": ids[:1], "scale": 2})
    job = await _wait(client, again.json()["id"])
    assert (job["skipped"], job["done"]) == (1, 0)
    assert [j["id"] for j in (await client.get("/api/upscale")).json()][0] == job["id"]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({}, 422),
        ({"image_ids": [999_999]}, 404),
        ({"paths": ["/etc/hostname"]}, 403),
        ({"paths": ["PICS/img1.jpg"], "scale": 5}, 422),
        ({"paths": ["PICS/img1.jpg"], "model": "nope"}, 422),
    ],
)
async def test_invalid_requests(client: httpx2.AsyncClient, body: dict, code: int) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    body = {k: [p.replace("PICS", str(pics)) for p in v] if k == "paths" else v
            for k, v in body.items()}  # fmt: skip
    response = await client.post("/api/upscale", json=body)
    assert response.status_code == code, response.text
