"""Videos in the catalog: import, media filter, poster thumbnail, playback, locked functions."""

import asyncio
import io
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import folder_import
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.manage_api import queue_video_check
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.thumbnail_cache import thumbnail_path
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.thumbnails import poster_marker
from yamm.shared.video import DIM_SHARE, dark_share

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
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.playback_jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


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
    client.last_import = await _wait(client, job.json())  # type: ignore[attr-defined]
    # the check queued behind the import uses the test's session, too: let it end first
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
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


# what a browser needs for each test video (``make_video``'s default codecs)
_PLANS = {
    ".mp4": "native",
    ".webm": "native",
    ".avi": "transcode",
    ".mkv": "transcode",
    ".flv": "transcode",
    ".wmv": "transcode",
    ".mpg": "transcode",
}


async def test_import_decides_whether_a_browser_plays_a_video(
    client: httpx2.AsyncClient,
) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    make_video(folder / "h264.mkv", seconds=1, codec="libx264")
    images = await _import(client)
    assert images["photo.png"]["video_playback"] is None
    assert {s: images[f"clip{s}"]["video_playback"] for s in VIDEO_FORMATS} == _PLANS
    assert images["h264.mkv"]["video_playback"] == "remux"
    convert = {n for n, plan in _PLANS.items() if plan != "native"}
    assert client.last_import["result"]["videos_to_convert"] == len(convert) + 1  # type: ignore[attr-defined]
    page = (await client.get("/api/catalog/images", params={"media": "convert"})).json()
    assert {i["filename"] for i in page["images"]} == {*(f"clip{s}" for s in convert), "h264.mkv"}


async def test_the_check_decides_it_for_videos_imported_before(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    await _import(client)
    await session.execute(update(CatalogImage).values(video_playback=None))
    await session.commit()
    progress = await run_maintenance(_factory(session), tmp_path / "c", "db", sizes=())
    assert progress.videos_checked == len(VIDEO_FORMATS)
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    plans = {i["filename"]: i["video_playback"] for i in page["images"]}
    assert plans == {"photo.png": None, **{f"clip{s}": p for s, p in _PLANS.items()}}
    again = await run_maintenance(_factory(session), tmp_path / "c", "db", sizes=())
    assert again.videos_checked == 0


async def test_the_check_renews_dim_posters_once(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    cache = tmp_path / "c"

    def cache_thumbnail(name: str, colour: str) -> Path:
        """A thumbnail as cached before: current by its modification time."""
        thumb = thumbnail_path(cache, "db", images[name]["id"], 64)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 48), colour).save(thumb, "WEBP")
        mtime = (folder / name).stat().st_mtime_ns
        os.utime(thumb, ns=(mtime, mtime))
        return thumb

    dim, bright = cache_thumbnail("clip.mp4", "black"), cache_thumbnail("clip.avi", "red")
    for name in ("clip.mp4", "clip.avi"):
        session.add(
            ImageEmbedding(file_path=str(folder / name), embedding=[0.1] * 1024, model_name="m")
        )
    await session.commit()

    progress = await run_maintenance(_factory(session), cache, "db", sizes=(64,))
    assert progress.posters_renewed == 1 and poster_marker(cache, "db").exists()
    with Image.open(dim) as img:
        assert dark_share(img) < DIM_SHARE  # the fade-in is skipped
    with Image.open(bright) as img:
        assert img.getpixel((0, 0))[1] < 50  # left alone
    kept = await session.scalars(select(ImageEmbedding.file_path))
    assert set(kept) == {str(folder / "clip.avi")}  # the old poster's vector is forgotten

    cache_thumbnail("clip.mp4", "black")  # later runs leave cached thumbnails alone
    again = await run_maintenance(_factory(session), cache, "db", sizes=(64,))
    assert again.posters_renewed == 0


async def test_undecided_videos_are_looked_at_in_a_job(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    await _import(client)
    state = client.state  # type: ignore[attr-defined]
    assert await queue_video_check(state) is None  # the import decided it
    await session.execute(update(CatalogImage).values(video_playback=None))
    await session.commit()
    (client.folder / "clip.avi").write_bytes(b"broken")  # type: ignore[attr-defined]
    job = await queue_video_check(state)
    assert job is not None and job is await queue_video_check(state)
    await state.jobs.wait_idle()
    _, result = job.snapshot()
    assert result == {
        "total": len(VIDEO_FORMATS), "checked": len(VIDEO_FORMATS),
        "videos_to_convert": 4, "failed": 1,
    }  # fmt: skip
    page = (await client.get("/api/catalog/images", params={"media": "convert"})).json()
    assert {i["filename"] for i in page["images"]} == {
        f"clip{s}" for s, plan in _PLANS.items() if plan != "native" and s != ".avi"
    }


async def test_extension_filter(client: httpx2.AsyncClient) -> None:
    await _import(client)

    async def names(**params: object) -> set[str]:
        page = (await client.get("/api/catalog/images", params=params)).json()
        return {i["filename"] for i in page["images"]}

    assert await names(extension="mkv") == {"clip.mkv"}
    assert await names(extension="MKV") == {"clip.mkv"}
    assert await names(extension="png") == {"photo.png"}
    assert await names(extension="mkv", media="image") == set()
    ids = (await client.get("/api/catalog/images/ids", params={"extension": "avi"})).json()["ids"]
    assert len(ids) == 1
    assert (await client.get("/api/catalog/images", params={"extension": "a/b"})).status_code == 422


async def test_every_file_reports_its_size(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    assert images["clip.mp4"]["file_size"] == (folder / "clip.mp4").stat().st_size
    assert images["clip.mp4"]["duration"] > 0
    assert images["photo.png"]["file_size"] == (folder / "photo.png").stat().st_size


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


async def _playback(client: httpx2.AsyncClient, video: dict, wait: bool = True) -> dict:
    url = f"/api/catalog/images/{video['id']}/playback"
    state = (await client.post(url)).json()
    for _ in range(500):
        if not wait or state["state"] not in {"queued", "running"}:
            break
        await asyncio.sleep(0.02)
        state = (await client.get(url)).json()
    return state


async def test_a_video_is_replaced_by_a_playable_version(client: httpx2.AsyncClient) -> None:
    video = (await _import(client))["clip.avi"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    (folder / "clip.avi.xmp").write_text("<x/>")
    mtime = (folder / "clip.avi").stat().st_mtime_ns
    rated = await client.patch(
        "/api/catalog/images", json={"image_ids": [video["id"]], "rating": 4}
    )
    assert rated.status_code == 200
    url = f"/api/catalog/images/{video['id']}/playback"
    assert (await client.get(url)).json()["state"] == "none"
    state = await _playback(client, video)
    assert state["state"] == "ready" and state["plan"] == "transcode", state
    # clip.mp4 is taken by another video
    assert state["url"].startswith(f"/api/catalog/images/{video['id']}/file?f=clip_1.mp4&v=")
    new = folder / "clip_1.mp4"
    assert new.is_file() and new.stat().st_mtime_ns == mtime
    assert not (folder / "clip.avi").exists() and not (folder / "clip.avi.xmp").exists()
    assert not list(folder.glob("*.tmp"))
    trashed = sorted(p.name for p in client.trash.rglob("*") if p.is_file())  # type: ignore[attr-defined]
    assert trashed == ["clip.avi", "clip.avi.xmp"]
    image = (await client.get("/api/catalog/images/by-id", params={"ids": video["id"]})).json()
    image = image[str(video["id"])]
    assert image["path"] == str(new) and image["filename"] == "clip_1.mp4"
    assert image["file_size"] == new.stat().st_size and image["rating"] == 4
    assert (image["width"], image["height"]) == (64, 48) and image["duration"] > 0
    assert image["video_playback"] == "native"
    whole = await client.get(state["url"])
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4"
    # asking again does not start a second job
    assert (await client.post(url)).json()["state"] == "ready"
    assert len(client.state.playback_jobs.list()) == 1  # type: ignore[attr-defined]
    # the folder import does not bring the old file back, nor the new one twice
    images = await _import(client)
    assert "clip.avi" not in images and list(images).count("clip_1.mp4") == 1


async def test_an_unplayable_mp4_is_replaced_under_its_name(
    client: httpx2.AsyncClient,
) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    make_video(folder / "odd.mp4", seconds=1, codec="mpeg4")
    (folder / "odd.mp4.xmp").write_text("<x/>")
    video = (await _import(client))["odd.mp4"]
    state = await _playback(client, video)
    assert state["state"] == "ready" and state["plan"] == "transcode", state
    assert (folder / "odd.mp4").is_file() and (folder / "odd.mp4.xmp").is_file()
    trashed = [p.name for p in client.trash.rglob("*") if p.is_file()]  # type: ignore[attr-defined]
    assert trashed == ["odd.mp4"]
    again = await client.post(f"/api/catalog/images/{video['id']}/playback")
    assert again.json()["state"] == "ready"
    image = (await client.get("/api/catalog/images/by-id", params={"ids": video["id"]})).json()
    assert image[str(video["id"])]["path"] == str(folder / "odd.mp4")


async def test_a_native_video_is_left_alone(client: httpx2.AsyncClient) -> None:
    video = (await _import(client))["clip.mp4"]
    state = await _playback(client, video)
    assert state["state"] == "none" and state["plan"] == "native"
    assert not list(client.trash.rglob("*"))  # type: ignore[attr-defined]


async def test_file_protection_refuses_replacing(client: httpx2.AsyncClient) -> None:
    video = (await _import(client))["clip.avi"]
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, protect_files=True)
    response = await client.post(f"/api/catalog/images/{video['id']}/playback")
    assert response.status_code == 403
    assert (client.folder / "clip.avi").is_file()  # type: ignore[attr-defined]


async def test_playback_only_for_videos(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    photo = await client.post(f"/api/catalog/images/{images['photo.png']['id']}/playback")
    assert photo.status_code == 409
    assert (await client.post("/api/catalog/images/99999/playback")).status_code == 404


async def test_a_poster_frame_chosen_by_hand(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    images = await _import(client)
    video, photo = images["clip.mp4"], images["photo.png"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    url = f"/api/catalog/images/{video['id']}"

    async def red() -> int:
        thumb = await client.get(f"{url}/thumbnail", params={"size": 64})
        with Image.open(io.BytesIO(thumb.content)) as img:
            return img.convert("RGB").getpixel((0, 0))[0]

    assert 60 < await red() < 160  # chosen by YAMM: past the dim fade-in
    session.add(
        ImageEmbedding(file_path=str(folder / "clip.mp4"), embedding=[0.1] * 1024, model_name="m")
    )
    await session.commit()

    answer = await client.put(f"{url}/poster", json={"seconds": 1.9})
    assert answer.status_code == 200 and answer.json() == {"poster_time": 1.9}
    assert await red() > 220  # the red end of the fade
    assert not list(await session.scalars(select(ImageEmbedding)))  # read from the old frame
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    assert {i["filename"]: i["poster_time"] for i in page["images"]}["clip.mp4"] == 1.9

    answer = await client.put(f"{url}/poster", json={"seconds": None})
    assert answer.json() == {"poster_time": None}
    assert await red() < 160

    assert (await client.put(f"{url}/poster", json={"seconds": 30})).status_code == 422
    assert (await client.put(f"{url}/poster", json={"seconds": -1})).status_code == 422
    other = f"/api/catalog/images/{photo['id']}/poster"
    assert (await client.put(other, json={"seconds": 1})).status_code == 409
