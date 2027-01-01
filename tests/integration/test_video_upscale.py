"""Upscaling catalog videos with Video2X (fake ``video2x``, run locally)."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import write_fake_video2x
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from ..gifs import moving_frames, write_gif
from ..video import make_video
from .catalog_data import clear_catalog

pytest.importorskip("av")


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    folder = tmp_path / "media" / "clips"
    folder.mkdir(parents=True)
    Image.new("RGB", (20, 10), "blue").save(folder / "photo.png")
    Image.new("RGB", (20, 10), "red").save(folder / "still.gif")
    write_gif(folder / "anim.gif", moving_frames(4, (101, 60)), [40, 80, 120, 300], loop=0)
    make_video(folder / "small.mp4", seconds=1, size=(400, 226))
    make_video(folder / "large.mp4", seconds=0.2, size=(1280, 720))
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path / "media",),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(
                section={"Video2xBinary": str(write_fake_video2x(tmp_path))},
                output_dir=tmp_path / "up",
            ),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = factory
    state = app.state.yamm
    state.context.catalog = replace(state.context.catalog, kind=CatalogKind.DIGITAL_ART)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.folder = folder  # type: ignore[attr-defined]
        c.out = tmp_path / "up"  # type: ignore[attr-defined]
        c.state = state  # type: ignore[attr-defined]
        job = await c.post("/api/catalog/import/folder", json={"folder": str(folder)})
        await _wait(c, f"/api/catalog/jobs/{job.json()['id']}")
        yield c
    await state.jobs.wait_idle()
    await state.upscale_jobs.wait_idle()
    await state.context.engine.dispose()


async def _wait(client: httpx2.AsyncClient, url: str) -> dict:
    for _ in range(1500):
        job = (await client.get(url)).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"order": "name"})).json()
    return {i["filename"]: i for i in page["images"]}


async def _upscale(client: httpx2.AsyncClient, *names: str, side: int | None = None) -> dict:
    images = await _images(client)
    started = await client.post(
        "/api/upscale/videos",
        json={"image_ids": [images[n]["id"] for n in names], "max_side": side},
    )
    assert started.status_code == 202, started.text
    return await _wait(client, f"/api/upscale/videos/{started.json()['id']}")


async def test_options(client: httpx2.AsyncClient) -> None:
    options = (await client.get("/api/upscale/videos/options")).json()
    assert options == {
        "offered": True,
        "available": True,
        "reason": None,
        "model": "realesr-animevideov3",
        "max_side": 1280,
        "sides": [1280, 640],
        "beside_source": True,
    }


async def test_a_small_video_gets_1280_and_can_be_restored(client: httpx2.AsyncClient) -> None:
    from yamm.shared.video import probe

    folder: Path = client.folder  # type: ignore[attr-defined]
    job = await _upscale(client, "small.mp4", "large.mp4")
    assert job["status"] == "done", job["error"]
    small, large = job["videos"]
    # 400 x 226 needs factor 4 (1600 x 904), then is scaled down to 1280, height even
    assert (small["status"], small["factor"], small["target_width"], small["target_height"]) == (
        "done",
        4,
        1280,
        724,
    )
    assert (large["status"], large["error"]) == ("skipped", "schon 1280 × 720")
    assert (job["done"], job["total"], job["fraction"]) == (2, 2, 1.0)

    meta = probe(folder / "small_x4.mp4")
    assert (meta.width, meta.height, meta.playback) == (1280, 724, "native")
    assert meta.duration == pytest.approx(1.0, abs=0.1)
    assert not [p for p in folder.iterdir() if p.suffix == ".part"]

    images = await _images(client)
    video = images["small_x4.mp4"]
    assert (video["width"], video["height"], video["video_playback"]) == (1280, 724, "native")
    assert video["original"]["filename"] == "small.mp4"
    assert video["original"]["model"] == "video2x:realesr-animevideov3"

    again = await _upscale(client, "small_x4.mp4")  # starts from the original
    assert again["videos"][0]["error"] == "schon hochskaliert"

    restored = await client.post(
        "/api/catalog/images/restore-original", json={"image_ids": [video["id"]]}
    )
    assert restored.json()["restored"] == 1
    back = (await _images(client))["small.mp4"]
    assert (back["width"], back["height"], back["original"]) == (400, 226, None)
    assert not (folder / "small_x4.mp4").exists()  # into the trash


async def test_no_frame_is_lost(client: httpx2.AsyncClient) -> None:
    import av

    folder: Path = client.folder  # type: ignore[attr-defined]

    def frames(name: str) -> int:
        with av.open(str(folder / name)) as video:
            return sum(1 for _ in video.decode(video=0))

    with av.open(str(folder / "small.mp4")) as video:
        # Video2X (and its fake) loses the last frames of such a video
        assert video.streams.video[0].codec_context.has_b_frames
    job = await _upscale(client, "small.mp4")
    assert job["videos"][0]["status"] == "done", job["error"]
    assert frames("small_x4.mp4") == frames("small.mp4") == 25


async def test_a_small_video_brought_to_640_instead(client: httpx2.AsyncClient) -> None:
    from yamm.shared.video import probe

    folder: Path = client.folder  # type: ignore[attr-defined]
    job = await _upscale(client, "small.mp4", side=640)
    assert job["status"] == "done", job["error"]
    small = job["videos"][0]
    # 400 x 226: x2 gives 800 x 452, scaled down to 640; the name tells the side
    assert (small["factor"], small["target_width"], small["target_height"]) == (2, 640, 362)
    assert small["output"].endswith("small_x2_640.mp4")
    meta = probe(folder / "small_x2_640.mp4")
    assert (meta.width, meta.height) == (640, 362)

    # later to 1280: its own file, the 640 one goes into the trash
    bigger = await _upscale(client, "small_x2_640.mp4")
    assert bigger["videos"][0]["status"] == "done"
    assert (folder / "small_x4.mp4").is_file()
    assert not (folder / "small_x2_640.mp4").exists()

    images = await _images(client)
    started = await client.post(
        "/api/upscale/videos", json={"image_ids": [images["small_x4.mp4"]["id"]], "max_side": 800}
    )
    assert started.status_code == 422 and "640" in started.json()["detail"]


async def test_a_generated_video_keeps_its_prompt(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, kind=CatalogKind.GENERATIVE)
    sidecar = folder / "small.json"
    sidecar.write_text(json.dumps({"filename": "small.mp4", "prompt": "a red fox"}))

    async def import_folder() -> None:
        job = await client.post("/api/catalog/import/folder", json={"folder": str(folder)})
        await _wait(client, f"/api/catalog/jobs/{job.json()['id']}")

    await import_folder()
    prompt_id = (await _images(client))["small.mp4"]["prompt_id"]
    assert prompt_id is not None

    job = await _upscale(client, "small.mp4")
    assert job["videos"][0]["status"] == "done", job["error"]
    assert (await _images(client))["small_x4.mp4"]["prompt_id"] == prompt_id
    await import_folder()  # links the prompts anew: by the original's name
    images = await _images(client)
    assert images["small_x4.mp4"]["prompt_id"] == prompt_id
    assert "small.mp4" not in images and sidecar.is_file()

    restored = await client.post(
        "/api/catalog/images/restore-original",
        json={"image_ids": [images["small_x4.mp4"]["id"]]},
    )
    assert restored.json()["restored"] == 1
    assert (await _images(client))["small.mp4"]["prompt_id"] == prompt_id
    assert sidecar.is_file()


async def test_only_videos_and_only_some_catalog_types(client: httpx2.AsyncClient) -> None:
    images = await _images(client)
    ids = {"image_ids": [images["photo.png"]["id"]]}
    photo = await client.post("/api/upscale/videos", json=ids)
    assert photo.status_code == 422 and "photo.png" in photo.json()["detail"]

    state = client.state  # type: ignore[attr-defined]
    for kind in (CatalogKind.MIXED, CatalogKind.PHOTO):
        state.context.catalog = replace(state.context.catalog, kind=kind)
        refused = await client.post(
            "/api/upscale/videos", json={"image_ids": [images["small.mp4"]["id"]]}
        )
        assert refused.status_code == 403, kind
        options = (await client.get("/api/upscale/videos/options")).json()
        assert (options["offered"], options["available"]) == (False, False)
    # images are still refused by the image upscaler
    refused = await client.post("/api/upscale", json={"image_ids": [images["small.mp4"]["id"]]})
    assert refused.status_code == 422


async def test_an_animated_gif_becomes_an_animated_webp(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    job = await _upscale(client, "anim.gif")
    assert job["status"] == "done", job["error"]
    (item,) = job["videos"]
    # 101 x 60 reaches no 1280: factor 4 is the limit
    assert (item["animated"], item["factor"], item["target_width"], item["target_height"]) == (
        True,
        4,
        404,
        240,
    )
    assert item["output"].endswith("anim_x4.webp")
    with Image.open(folder / "anim_x4.webp") as webp:
        assert (webp.format, webp.size, getattr(webp, "n_frames", 1)) == ("WEBP", (404, 240), 4)
    assert not [p for p in folder.iterdir() if p.suffix == ".part"]

    images = await _images(client)
    shown = images["anim_x4.webp"]
    assert (shown["width"], shown["height"], shown["media_type"]) == (404, 240, "image")
    assert shown["original"]["filename"] == "anim.gif"
    again = await _upscale(client, "anim_x4.webp")  # starts from the GIF
    assert again["videos"][0]["error"] == "schon hochskaliert"


async def test_still_gifs_are_refused_animated_ones_go_no_image_way(
    client: httpx2.AsyncClient,
) -> None:
    images = await _images(client)
    still = await client.post(
        "/api/upscale/videos", json={"image_ids": [images["still.gif"]["id"]]}
    )
    assert still.status_code == 422 and "still.gif" in still.json()["detail"]
    animated = await client.post(
        "/api/upscale", json={"image_ids": [images["anim.gif"]["id"]], "scale": 2}
    )
    assert animated.status_code == 422 and "anim.gif" in animated.json()["detail"]


async def test_file_protection_writes_into_the_output_dir(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, protect_files=True)
    job = await _upscale(client, "small.mp4")
    assert job["videos"][0]["status"] == "done"
    assert (client.out / "small_x4.mp4").is_file()  # type: ignore[attr-defined]
    assert not (client.folder / "small_x4.mp4").exists()  # type: ignore[attr-defined]
    assert "small.mp4" in await _images(client)  # the catalog keeps the original


async def test_the_job_overview_lists_it(client: httpx2.AsyncClient) -> None:
    job = await _upscale(client, "small.mp4")
    jobs = (await client.get("/api/jobs")).json()
    listed = next(j for j in jobs["finished"] if j["id"] == job["id"])
    assert (listed["kind"], listed["queue"], listed["done"], listed["total"]) == (
        "video_upscale",
        "Hochskalieren",
        1,
        1,
    )
    assert (await client.get("/api/upscale")).json() == []  # image jobs only


async def test_cancelling_stops_the_running_video(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    make_video(folder / "slow.mp4", seconds=1, size=(320, 180))
    job = await client.post("/api/catalog/import/folder", json={"folder": str(folder)})
    await _wait(client, f"/api/catalog/jobs/{job.json()['id']}")
    images = await _images(client)
    started = (
        await client.post("/api/upscale/videos", json={"image_ids": [images["slow.mp4"]["id"]]})
    ).json()
    url = f"/api/upscale/videos/{started['id']}"
    for _ in range(500):
        running = (await client.get(url)).json()
        if running["phase"] == "video2x" and running["fraction"] > 0:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("video2x did not start")
    assert (await client.post(f"/api/jobs/{started['id']}/cancel")).status_code == 200
    cancelled = await _wait(client, url)
    assert cancelled["status"] == "cancelled"
    assert cancelled["videos"][0]["status"] == "pending"
    assert sorted(p.name for p in folder.iterdir()) == [
        "anim.gif", "large.mp4", "photo.png", "slow.mp4", "small.mp4", "still.gif",
    ]  # fmt: skip
