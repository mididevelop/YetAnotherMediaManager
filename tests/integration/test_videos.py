"""Videos in the catalog: import, media filter, poster thumbnail, playback, locked functions."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import folder_import
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from ..video import VIDEO_FORMATS, make_video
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
    folder = root / "clips"
    folder.mkdir(parents=True)
    Image.new("RGB", (20, 10), "blue").save(folder / "photo.png")
    for suffix in VIDEO_FORMATS:
        make_video(folder / f"clip{suffix}", seconds=2, size=(64, 48))
    (folder / "clip.mp4.xmp").write_text("<x/>")  # not a media file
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


async def _import(client: httpx2.AsyncClient) -> dict[str, dict]:
    folder = str(client.folder)  # type: ignore[attr-defined]
    job = await client.post("/api/catalog/import/folder", json={"folder": folder})
    await _wait(client, job.json())
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return {i["filename"]: i for i in page["images"]}


async def test_import_reads_size_duration_and_date(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    assert set(images) == {"photo.png", *(f"clip{s}" for s in VIDEO_FORMATS)}
    assert images["photo.png"]["media_type"] == "image"
    assert images["photo.png"]["duration"] is None
    for suffix in VIDEO_FORMATS:
        video = images[f"clip{suffix}"]
        assert video["media_type"] == "video"
        assert (video["width"], video["height"]) == (64, 48)
        assert 0.5 < video["duration"] < 3.5
        assert video["taken_at"] and video["taken_source"] in {"video", "file"}
    stats = (await client.get("/api/catalog/stats")).json()
    assert stats["images"] == 1 + len(VIDEO_FORMATS) and stats["video"] is True


async def test_media_filter(client: httpx2.AsyncClient) -> None:
    await _import(client)

    async def names(**params: object) -> set[str]:
        page = (await client.get("/api/catalog/images", params=params)).json()
        return {i["filename"] for i in page["images"]}

    assert await names(media="image") == {"photo.png"}
    assert await names(media="video") == {f"clip{s}" for s in VIDEO_FORMATS}
    ids = (await client.get("/api/catalog/images/ids", params={"media": "video"})).json()["ids"]
    assert len(ids) == len(VIDEO_FORMATS)
    assert (await client.get("/api/catalog/images", params={"media": "audio"})).status_code == 422


async def test_thumbnail_is_a_poster_and_file_supports_ranges(client: httpx2.AsyncClient) -> None:
    video = (await _import(client))["clip.mp4"]
    thumb = await client.get(f"/api/catalog/images/{video['id']}/thumbnail", params={"size": 256})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
    whole = await client.get(f"/api/catalog/images/{video['id']}/file")
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4"
    part = await client.get(
        f"/api/catalog/images/{video['id']}/file", headers={"Range": "bytes=0-99"}
    )
    assert part.status_code == 206 and len(part.content) == 100
    assert part.headers["content-range"].startswith("bytes 0-99/")


async def test_videos_cannot_be_upscaled(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    response = await client.post("/api/upscale", json={"image_ids": [images["clip.avi"]["id"]]})
    assert response.status_code == 422 and "clip.avi" in response.json()["detail"]


async def test_delete_takes_the_sidecar_along(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    response = await client.post(
        "/api/catalog/images/delete", json={"image_ids": [images["clip.mp4"]["id"]]}
    )
    assert response.status_code == 200
    assert not (folder / "clip.mp4").exists() and not (folder / "clip.mp4.xmp").exists()
    trashed = [p.name for p in client.trash.rglob("*") if p.is_file()]  # type: ignore[attr-defined]
    assert sorted(trashed) == ["clip.mp4", "clip.mp4.xmp"]


async def test_without_the_extra_videos_are_left_out(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(folder_import, "video_installed", lambda: False)
    with caplog.at_level(logging.WARNING):
        images = await _import(client)
    assert set(images) == {"photo.png"}
    assert "uv sync --extra video" in caplog.text
