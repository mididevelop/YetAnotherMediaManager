"""Videos from catalog images: preview, job, new catalog video, order, limits."""

import asyncio
import math
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM, ImageClipEmbedding
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import imagevideo_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.thumbnails import DISPLAY_SIZE
from yamm.shared.video import probe, video_installed

from ..video import make_video
from .catalog_data import clear_catalog

pytestmark = pytest.mark.skipif(not video_installed(), reason="needs the video extra")

RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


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
    folder = root / "frames"
    folder.mkdir(parents=True)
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
        c.out = tmp_path / "up"  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.imagevideo_jobs.wait_idle()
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
    await _wait(client, job.json())
    # the maintenance job queued after the import shares the test's session: let it end
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    return await _images(client)


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return {i["filename"]: i for i in page["images"]}


async def _frames(client: httpx2.AsyncClient) -> dict[str, dict]:
    """Import frame_1 (red), frame_2 (green) and frame_10 (blue), named to test the order."""
    folder: Path = client.folder  # type: ignore[attr-defined]
    for name, colour in (("frame_10", BLUE), ("frame_2", GREEN), ("frame_1", RED)):
        Image.new("RGB", (64, 48), colour).save(folder / f"{name}.png")
    return await _import(client)


async def _video(client: httpx2.AsyncClient, ids: list[int], **extra: object) -> dict:
    started = await client.post("/api/image-video", json={"image_ids": ids, **extra})
    assert started.status_code == 202, started.text
    job = started.json()
    for _ in range(500):
        job = (await client.get(f"/api/image-video/{job['id']}")).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("video job did not finish")


def _colours(path: Path) -> list[tuple[int, int, int]]:
    """Return the colour of every frame, snapped to red, green, blue or black."""
    import av  # noqa: PLC0415 - optional extra

    def snap(pixel: tuple[int, ...]) -> tuple[int, int, int]:
        return tuple(255 if c > 128 else 0 for c in pixel[:3])  # type: ignore[return-value]

    with av.open(str(path)) as container:
        return [snap(f.to_image().getpixel((32, 24))) for f in container.decode(video=0)]


async def test_availability_is_reported(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/image-video")).json() == {"available": True}


async def test_sequence_becomes_a_catalog_video_with_the_data_of_the_first(
    client: httpx2.AsyncClient,
) -> None:
    images = await _frames(client)
    first = images["frame_1.png"]["id"]
    await client.post("/api/catalog/tagging", json={"image_ids": [first], "add": ["Clip|Frame"]})
    await client.patch(
        "/api/catalog/images", json={"image_ids": [first], "rating": 4, "title": "T"}
    )
    ids = [i["id"] for i in images.values()]
    job = await _video(client, ids, fps=10)
    assert job["status"] == "done", job["error"]
    assert job["filename"] == "frame_1_video.mp4" and job["progress"] == 1.0
    folder: Path = client.folder  # type: ignore[attr-defined]
    target = folder / "frame_1_video.mp4"
    assert _colours(target) == [RED, GREEN, BLUE]  # natural order: 1, 2, 10
    assert not (folder / "frame_1_video.mp4.part").exists()
    new = (await _images(client))["frame_1_video.mp4"]
    assert new["id"] == job["image_id"]
    assert (new["media_type"], new["video_playback"]) == ("video", "native")
    assert (new["width"], new["height"], new["rating"], new["title"]) == (64, 48, 4, "T")
    assert "Clip|Frame" in new["tags"]
    assert all((folder / f"{n}.png").exists() for n in ("frame_1", "frame_2", "frame_10"))


async def test_without_inheriting_the_video_starts_empty(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    first = images["frame_1.png"]["id"]
    await client.patch("/api/catalog/images", json={"image_ids": [first], "rating": 4})
    job = await _video(client, [i["id"] for i in images.values()], inherit=False)
    assert job["status"] == "done", job["error"]
    new = (await _images(client))["frame_1_video.mp4"]
    assert (new["id"], new["rating"], new["tags"]) == (job["image_id"], 0, [])


async def test_grid_order_reversed_with_pingpong(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [images[f"frame_{n}.png"]["id"] for n in (2, 10, 1)]
    job = await _video(client, ids, order="grid", reverse=True, pingpong=True, name="hin")
    assert job["status"] == "done", job["error"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    assert job["filename"] == "hin.mp4"
    assert _colours(folder / "hin.mp4") == [RED, BLUE, GREEN, BLUE]


async def test_seconds_per_image_hold_every_image(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    body = {"image_ids": ids, "fps": 30, "seconds_per_image": 1.5}
    preview = (await client.post("/api/image-video/preview", json=body)).json()
    assert (preview["frames"], preview["seconds"]) == (9, 4.5)  # 3 frames each at 2 fps
    job = await _video(client, ids, fps=30, seconds_per_image=1.5)
    assert job["status"] == "done", job["error"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    target = folder / "frame_1_video.mp4"
    assert _colours(target) == [RED] * 3 + [GREEN] * 3 + [BLUE] * 3
    assert probe(target).duration == pytest.approx(4.5, abs=0.1)
    for bad in (0, 0.05, 1.25, 61):
        response = await client.post(
            "/api/image-video/preview", json={"image_ids": ids, "seconds_per_image": bad}
        )
        assert response.status_code == 422, bad


async def test_every_tenth_of_a_second_is_a_time_for_an_image(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    for tenths in range(1, 601):
        body = {"image_ids": ids, "seconds_per_image": tenths / 10}
        response = await client.post("/api/image-video/preview", json=body)
        assert response.status_code == 200, tenths
        assert response.json()["seconds"] == pytest.approx(3 * tenths / 10), tenths


async def test_short_times_with_cuts_and_fades(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    folder: Path = client.folder  # type: ignore[attr-defined]
    job = await _video(client, ids, seconds_per_image=0.3, name="cut")
    assert job["status"] == "done", job["error"]
    assert _colours(folder / "cut.mp4") == [RED] * 3 + [GREEN] * 3 + [BLUE] * 3
    fade = {"seconds_per_image": 0.2, "transition": "fade", "fade_seconds": 0.1}
    job = await _video(client, ids, **fade, name="fade")
    assert job["status"] == "done", job["error"]
    colours = _colours(folder / "fade.mp4")
    assert len(colours) == 18  # 6 frames an image, the last 3 blend into the next one
    assert colours[:3] == [RED] * 3 and colours[-6:] == [BLUE] * 6


async def test_four_frames_per_second_by_default(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    body = {"image_ids": [i["id"] for i in images.values()]}
    preview = (await client.post("/api/image-video/preview", json=body)).json()
    assert preview["seconds"] == 0.75


async def test_preview_counts_frames_and_skipped_images(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    make_video(folder / "clip.mp4")
    images = await _frames(client)
    rejected = images["frame_2.png"]["id"]
    await client.patch("/api/catalog/images", json={"image_ids": [rejected], "rejected": True})
    ids = [i["id"] for i in images.values()] + [999_999]
    response = await client.post(
        "/api/image-video/preview", json={"image_ids": ids, "fps": 4, "repeat": 3}
    )
    assert response.status_code == 200, response.text
    preview = response.json()
    assert (preview["images"], preview["frames"], preview["seconds"]) == (2, 6, 1.5)
    assert preview["skipped"] == {
        "rejected": 1,
        "videos": 1,
        "pdfs": 0,
        "missing": 0,
        "unknown": 1,
    }
    assert preview["first"]["filename"] == "frame_1.png"
    order = [images[f"frame_{n}.png"]["id"] for n in (1, 10)]  # usable ones, by name
    assert preview["ids"] == order


async def test_preview_lists_the_order_only_for_few_images(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    images = await _frames(client)
    ids = [images[f"frame_{n}.png"]["id"] for n in (10, 1, 2)]
    body = {"image_ids": ids, "order": "manual", "reverse": True}
    preview = (await client.post("/api/image-video/preview", json=body)).json()
    assert preview["ids"] == ids[::-1]
    monkeypatch.setattr(imagevideo_api, "MAX_MANUAL", 2)
    preview = (await client.post("/api/image-video/preview", json=body)).json()
    assert (preview["images"], preview["ids"]) == (3, [])


async def test_file_protection_writes_to_the_output_folder(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    client.state.context.catalog = replace(  # type: ignore[attr-defined]
        client.state.context.catalog,  # type: ignore[attr-defined]
        protect_files=True,
    )
    job = await _video(client, [i["id"] for i in images.values()])
    assert job["status"] == "done", job["error"]
    assert [p.name for p in client.out.iterdir()] == ["frame_1_video.mp4"]  # type: ignore[attr-defined]
    assert not (client.folder / "frame_1_video.mp4").exists()  # type: ignore[attr-defined]


async def test_a_second_video_does_not_overwrite_the_first(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    first, second = await _video(client, ids), await _video(client, ids)
    assert (first["filename"], second["filename"]) == ("frame_1_video.mp4", "frame_1_video2.mp4")


async def test_the_job_is_listed_on_its_queue(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    job = await _video(client, [i["id"] for i in images.values()])
    jobs = (await client.get("/api/jobs")).json()
    listed = next(j for j in jobs["finished"] if j["id"] == job["id"])
    assert (listed["queue"], listed["kind"]) == ("Bildvideos", "imagevideo")


async def test_unsuitable_requests_are_refused(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    await client.patch("/api/catalog/images", json={"image_ids": ids, "rejected": True})
    nothing = await client.post("/api/image-video", json={"image_ids": ids})
    assert nothing.status_code == 422 and "Keine Bilder" in nothing.text
    await client.patch("/api/catalog/images", json={"image_ids": ids, "rejected": False})
    monkeypatch.setattr(imagevideo_api, "MAX_FRAMES", 5)
    too_long = await client.post("/api/image-video", json={"image_ids": ids, "repeat": 2})
    assert too_long.status_code == 422 and "zu viele" in too_long.text
    for bad in ({"fps": 0}, {"fps": 61}, {"repeat": 21}, {"name": "../x"}, {"size": "999"}):
        response = await client.post("/api/image-video", json={"image_ids": ids, **bad})
        assert response.status_code == 422, bad
    assert (await client.get("/api/image-video/nope")).status_code == 404
    assert (await client.post("/api/image-video/nope/cancel")).status_code == 404


async def test_tiff_frames_are_read_through_the_display_copy(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    Image.new("RGB", (64, 48), RED).save(folder / "a.png")
    Image.new("RGB", (64, 48), GREEN).save(folder / "b.tif")
    images = await _import(client)
    job = await _video(client, [i["id"] for i in images.values()])
    assert job["status"] == "done", job["error"]
    assert _colours(folder / "a_video.mp4") == [RED, GREEN]
    cache = client.state.settings.cache_dir  # type: ignore[attr-defined]
    assert any(cache.rglob(f"{images['b.tif']['id']}_{DISPLAY_SIZE}.webp"))


def _vector(angle: float, dim: int) -> list[float]:
    """A unit vector at ``angle`` in the first plane: neighbours in angle look alike."""
    return [math.cos(angle), math.sin(angle)] + [0.0] * (dim - 2)


async def _shots(client: httpx2.AsyncClient) -> dict[str, dict]:
    """Import shot_1 … shot_5 (named in the order of shooting, not of their look)."""
    folder: Path = client.folder  # type: ignore[attr-defined]
    for n in range(1, 6):
        Image.new("RGB", (64, 48), (40 * n, 0, 0)).save(folder / f"shot_{n}.png")
    return await _import(client)


async def _flow_preview(client: httpx2.AsyncClient, ids: list[int]) -> dict:
    response = await client.post(
        "/api/image-video/preview", json={"image_ids": ids, "order": "flow"}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_flow_order_puts_alike_images_next_to_each_other(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    images = await _shots(client)
    # the look: shot_1 near shot_4 near shot_2 near shot_5; shot_3 is not analysed yet
    angles = {1: 0.0, 4: 0.1, 2: 0.25, 5: 0.4}
    for n, angle in angles.items():
        path = images[f"shot_{n}.png"]["path"]
        session.add(
            ImageEmbedding(file_path=path, embedding=_vector(angle, EMBEDDING_DIM), model_name="t")
        )
    await session.commit()
    ids = [i["id"] for i in images.values()]
    preview = await _flow_preview(client, ids)
    names = {i["id"]: name for name, i in images.items()}
    assert [names[i] for i in preview["ids"]] == [
        "shot_1.png",
        "shot_4.png",
        "shot_2.png",
        "shot_5.png",
        "shot_3.png",
    ]
    assert (preview["unordered"], preview["first"]["filename"]) == (1, "shot_1.png")

    # once shot_3 is analysed it finds its place (the cached order is not used any more)
    path = images["shot_3.png"]["path"]
    session.add(
        ImageEmbedding(file_path=path, embedding=_vector(0.05, EMBEDDING_DIM), model_name="t")
    )
    await session.commit()
    preview = await _flow_preview(client, ids)
    assert [names[i] for i in preview["ids"]][:3] == ["shot_1.png", "shot_3.png", "shot_4.png"]
    assert preview["unordered"] == 0


async def test_flow_order_falls_back_to_content_vectors(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    images = await _shots(client)
    for n, angle in {1: 0.0, 2: 0.3, 3: 0.1, 4: 0.4, 5: 0.2}.items():
        image_id = images[f"shot_{n}.png"]["id"]
        session.add(
            ImageClipEmbedding(
                image_id=image_id, embedding=_vector(angle, CLIP_EMBEDDING_DIM), model_name="t"
            )
        )
    await session.commit()
    preview = await _flow_preview(client, [i["id"] for i in images.values()])
    names = {i["id"]: name for name, i in images.items()}
    order = [names[i] for i in preview["ids"]]
    assert order == ["shot_1.png", "shot_3.png", "shot_5.png", "shot_2.png", "shot_4.png"]
    assert preview["unordered"] == 0


async def test_flow_order_without_any_vectors_keeps_the_names(client: httpx2.AsyncClient) -> None:
    images = await _shots(client)
    preview = await _flow_preview(client, [i["id"] for i in images.values()])
    names = {i["id"]: name for name, i in images.items()}
    assert [names[i] for i in preview["ids"]] == [f"shot_{n}.png" for n in range(1, 6)]
    assert preview["unordered"] == 5


async def test_images_cross_fade_at_24_fps(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    body = {"seconds_per_image": 1, "transition": "fade", "fade_seconds": 0.4}
    preview = (
        await client.post("/api/image-video/preview", json={"image_ids": ids, **body})
    ).json()
    assert (preview["frames"], preview["seconds"]) == (90, 3.0)  # the fades overlap
    job = await _video(client, ids, **body)
    assert job["status"] == "done", job["error"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    colours = _colours(folder / "frame_1_video.mp4")
    assert len(colours) == 90
    # 30 frames an image, the last 12 of the first two blend into the next one
    assert colours[:18] == [RED] * 18 and colours[-30:] == [BLUE] * 30
    assert colours[18:30] != [RED] * 12  # red goes over into green
    assert GREEN in colours[30:48]


async def test_a_fade_needs_seconds_per_image_and_room(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    for body in (
        {"transition": "fade"},
        {"seconds_per_image": 1, "transition": "fade", "fade_seconds": 0.6},
        {"seconds_per_image": 5, "transition": "fade", "fade_seconds": 2.5},
        {"seconds_per_image": 0.1, "transition": "fade", "fade_seconds": 0.1},
    ):
        response = await client.post("/api/image-video/preview", json={"image_ids": ids, **body})
        assert response.status_code == 422, body


SHOW = {"mode": "slideshow", "seconds_per_image": 1, "order": "grid"}


async def test_a_slideshow_is_a_16_9_video_at_30_fps(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [images[f"frame_{n}.png"]["id"] for n in (10, 1)]
    body = {**SHOW, "size": "720", "transition": "fade", "fade_seconds": 0.2}
    preview = await client.post("/api/image-video/preview", json={"image_ids": ids, **body})
    assert (preview.json()["frames"], preview.json()["seconds"]) == (60, 2.0)
    job = await _video(client, ids, **body)
    assert job["status"] == "done", job["error"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    video = probe(folder / "frame_10_video.mp4")
    assert (video.width, video.height) == (1280, 720)  # not the 4:3 of the first image
    assert video.duration == pytest.approx(2.0, abs=0.1)


async def test_a_slideshow_holds_cut_images_at_the_chosen_rate(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [images[f"frame_{n}.png"]["id"] for n in (1, 2)]
    job = await _video(client, ids, **SHOW, fps=25)  # the size of the first image
    assert job["status"] == "done", job["error"]
    folder: Path = client.folder  # type: ignore[attr-defined]
    assert _colours(folder / "frame_1_video.mp4") == [RED] * 25 + [GREEN] * 25


@pytest.mark.parametrize("seconds", [1, 3, 5])
async def test_a_fade_of_half_an_image_fits_at_25_fps(
    client: httpx2.AsyncClient, seconds: int
) -> None:
    images = await _frames(client)
    fade = {"transition": "fade", "fade_seconds": min(2.0, seconds / 2), "fps": 25}
    body = {"image_ids": [images["frame_1.png"]["id"]], **SHOW, "seconds_per_image": seconds}
    job = await client.post("/api/image-video", json=body | fade)
    assert job.status_code == 202, job.text
    await client.state.imagevideo_jobs.wait_idle()  # type: ignore[attr-defined]


async def test_unsuitable_slideshows_are_refused(client: httpx2.AsyncClient) -> None:
    images = await _frames(client)
    ids = [i["id"] for i in images.values()]
    for bad in (
        {"seconds_per_image": None},
        {"seconds_per_image": 1.5},
        {"transition": "fade", "fade_seconds": 0.1},
        {"fps": 24},
        {"fit": "stretch"},
    ):
        response = await client.post(
            "/api/image-video/preview", json={"image_ids": ids, **SHOW, **bad}
        )
        assert response.status_code == 422, bad
