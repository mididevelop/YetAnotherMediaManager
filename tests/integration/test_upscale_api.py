"""Upscale queue of the thumbnail viewer with a fake ``upscayl-bin``."""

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

from tests.fakes import write_fake_upscayl
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    pics = tmp_path / "pics"
    pics.mkdir()
    for n in (1, 2):
        Image.new("RGB", (40, 30), "red").save(pics / f"img{n}.jpg")
    Image.new("RGB", (10, 10), "red").save(pics / "broken.png")
    await load_catalog(session, DarktableData([_img(1, str(pics)), _img(2, str(pics))], [], []))
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "upscayl-standard-4x.param").touch()
    (tmp_path / "models" / "fast.param").touch()
    settings = ThumbnailViewerSettings(
        database=test_database,
        roots=(pics,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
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

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = same_session
    app.state.yamm.session_factory = factory  # jobs see the rolled-back test data
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        c.pics = pics  # type: ignore[attr-defined]
        c.out = tmp_path / "upscaled"  # type: ignore[attr-defined]
        c.trash = tmp_path / "trash"  # type: ignore[attr-defined]
        c.app = app  # type: ignore[attr-defined]
        yield c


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


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"order": "name"})).json()
    return {i["filename"]: i for i in page["images"]}


async def test_upscale_catalog_images_and_paths(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    out: Path = client.out  # type: ignore[attr-defined]
    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]

    options = (await client.get("/api/upscale/options")).json()
    assert options["beside_source"] is True
    started = await client.post(
        "/api/upscale",
        json={"image_ids": ids, "paths": [str(pics / "broken.png")], "scale": 2},
    )
    assert started.status_code == 202, started.text
    assert (started.json()["total"], started.json()["scale"]) == (3, 2)

    job = await _wait(client, started.json()["id"])
    assert job["status"] == "done"  # failed images do not fail the whole job
    assert (job["done"], job["failed"], job["finished"], job["current"]) == (2, 1, 3, None)
    failed = next(i for i in job["items"] if i["status"] == "failed")
    assert failed["error"] == "decode image failed"
    assert failed["output"] == str(out / "broken_x2.png")  # a file of the folder view
    # catalog images: next to the original, in its format; the original stays
    assert sorted(p.name for p in pics.iterdir()) == [
        "broken.png", "img1.jpg", "img1_x2.jpg", "img2.jpg", "img2_x2.jpg",
    ]  # fmt: skip

    # the catalog images now show the upscaled files
    images = await _images(client)
    assert sorted(images) == ["img1_x2.jpg", "img2_x2.jpg"]
    img1 = images["img1_x2.jpg"]
    assert (img1["path"], img1["width"], img1["height"]) == (str(pics / "img1_x2.jpg"), 80, 60)
    assert img1["original"] == {
        "path": str(pics / "img1.jpg"),
        "filename": "img1.jpg",
        "width": 100,  # as the catalog knew it
        "height": 80,
        "model": "upscayl-standard-4x",
        "scale": 2,
    }
    assert img1["upscales"] == []  # the file it shows is not listed as another version
    file = await client.get(f"/api/catalog/images/{img1['id']}/file")
    assert file.status_code == 200 and file.headers["content-type"] == "image/jpeg"
    by_id = (await client.get("/api/catalog/images/by-id", params={"ids": ids})).json()
    assert sorted(i["filename"] for i in by_id.values()) == ["img1_x2.jpg", "img2_x2.jpg"]

    # the same factor again: the result exists, nothing changes
    again = await client.post("/api/upscale", json={"image_ids": [img1["id"]], "scale": 2})
    job = await _wait(client, again.json()["id"])
    assert (job["skipped"], job["done"]) == (1, 0)
    assert job["items"][0]["input"] == str(pics / "img1.jpg")  # always from the original

    # another factor: from the original; the previous result goes into the trash
    four = await client.post("/api/upscale", json={"image_ids": [img1["id"]], "scale": 4})
    job = await _wait(client, four.json()["id"])
    assert job["done"] == 1
    images = await _images(client)
    assert images["img1_x4.jpg"]["original"]["path"] == str(pics / "img1.jpg")
    assert (images["img1_x4.jpg"]["width"], images["img1_x4.jpg"]["original"]["scale"]) == (160, 4)
    assert not (pics / "img1_x2.jpg").exists()
    trash: Path = client.trash  # type: ignore[attr-defined]
    assert [p.name for p in trash.rglob("img1_x2.jpg")] == ["img1_x2.jpg"]
    assert [j["id"] for j in (await client.get("/api/upscale")).json()][0] == job["id"]


async def test_restore_original(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    trash: Path = client.trash  # type: ignore[attr-defined]
    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]
    (pics / "img1_x2.jpg.xmp").write_text("<x/>")  # an XMP export of the upscaled file
    job = await client.post("/api/upscale", json={"image_ids": ids, "scale": 2})
    await _wait(client, job.json()["id"])
    images = await _images(client)

    restored = await client.post(
        "/api/catalog/images/restore-original", json={"image_ids": [images["img1_x2.jpg"]["id"]]}
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored"] == 1 and restored.json()["failed"] == {}
    assert sorted(Path(p).name for p in restored.json()["moved"]) == [
        "img1_x2.jpg", "img1_x2.jpg.xmp",
    ]  # fmt: skip
    assert len(list(trash.rglob("img1_x2.jpg"))) == 1
    images = await _images(client)
    img1 = images["img1.jpg"]
    assert (img1["path"], img1["width"], img1["original"]) == (str(pics / "img1.jpg"), 100, None)
    assert "img2_x2.jpg" in images  # only the chosen image

    # the original of the other one is gone: it keeps its upscaled file
    (pics / "img2.jpg").unlink()
    failed = await client.post(
        "/api/catalog/images/restore-original", json={"image_ids": [images["img2_x2.jpg"]["id"]]}
    )
    assert failed.json()["restored"] == 0
    assert "original is gone" in failed.json()["failed"][str(pics / "img2_x2.jpg")]


async def test_delete_keeps_or_moves_the_original(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    for n in (1, 2):
        (pics / f"img{n}.json").write_text("{}")  # sidecar named after the original
    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]
    job = await client.post("/api/upscale", json={"image_ids": ids, "scale": 2})
    await _wait(client, job.json()["id"])
    images = await _images(client)
    one, two = images["img1_x2.jpg"]["id"], images["img2_x2.jpg"]["id"]

    preview = await client.post("/api/catalog/images/delete/preview", json={"image_ids": [one]})
    assert preview.json()["originals"] == 1
    assert [Path(f).name for f in preview.json()["files"]] == ["img1_x2.jpg"]
    deleted = await client.post("/api/catalog/images/delete", json={"image_ids": [one]})
    assert deleted.json()["images"] == 1
    assert (pics / "img1.jpg").exists() and (pics / "img1.json").exists()  # kept
    assert not (pics / "img1_x2.jpg").exists()

    body = {"image_ids": [two], "with_originals": True}
    preview = await client.post("/api/catalog/images/delete/preview", json=body)
    assert sorted(Path(f).name for f in preview.json()["files"]) == [
        "img2.jpg", "img2.json", "img2_x2.jpg",
    ]  # fmt: skip
    await client.post("/api/catalog/images/delete", json=body)
    assert not (pics / "img2.jpg").exists() and not (pics / "img2.json").exists()
    assert await _images(client) == {}


async def test_folder_import_skips_originals(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    img1 = (await _images(client))["img1.jpg"]["id"]
    job = await client.post("/api/upscale", json={"image_ids": [img1], "scale": 2})
    await _wait(client, job.json()["id"])
    (pics / "broken.png").unlink()

    started = await client.post("/api/catalog/import/folder", json={"folder": str(pics)})
    assert started.status_code == 202, started.text
    for _ in range(300):
        state = (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()
        if state["status"] in {"done", "failed"}:
            break
        await asyncio.sleep(0.02)
    assert state["status"] == "done", state["error"]
    assert (state["result"]["imported"], state["result"]["already_known"]) == (0, 3)
    assert sorted(await _images(client)) == ["img1_x2.jpg", "img2.jpg"]
    await client.app.state.yamm.jobs.wait_idle()  # type: ignore[attr-defined]


async def test_prompt_and_json_export_of_an_upscaled_image(client: httpx2.AsyncClient) -> None:
    pics: Path = client.pics  # type: ignore[attr-defined]
    (pics / "img1.json").write_text(json.dumps({"filename": "img1.jpg", "prompt": "a fox"}))
    img1 = (await _images(client))["img1.jpg"]["id"]
    job = await client.post("/api/upscale", json={"image_ids": [img1], "scale": 2})
    await _wait(client, job.json()["id"])

    # the prompt sidecar is named after the original: it still belongs to the image
    started = await client.post("/api/catalog/import/prompts", json={"folder": str(pics)})
    for _ in range(300):
        state = (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()
        if state["status"] in {"done", "failed"}:
            break
        await asyncio.sleep(0.02)
    assert state["status"] == "done", state["error"]
    assert (await _images(client))["img1_x2.jpg"]["prompt_id"] is not None

    exported = await client.post("/api/catalog/export/json", json={"image_ids": [img1]})
    (record,) = exported.json()["images"]
    assert (record["path"], record["filename"]) == (str(pics / "img1_x2.jpg"), "img1_x2.jpg")
    assert (record["version"], record["width"], record["height"]) == (0, 80, 60)
    assert record["original"] == {
        "path": str(pics / "img1.jpg"),
        "filename": "img1.jpg",
        "width": 100,
        "height": 80,
        "model": "upscayl-standard-4x",
        "scale": 2,
    }
    assert record["prompt"]["effective"] == "a fox"
    await client.app.state.yamm.jobs.wait_idle()  # type: ignore[attr-defined]


async def test_file_protection_keeps_the_output_folder(client: httpx2.AsyncClient) -> None:
    out: Path = client.out  # type: ignore[attr-defined]
    state = client.app.state.yamm  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, protect_files=True)
    assert (await client.get("/api/upscale/options")).json()["beside_source"] is False
    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]
    job = await client.post("/api/upscale", json={"image_ids": ids, "scale": 2})
    await _wait(client, job.json()["id"])
    assert sorted(p.name for p in out.iterdir()) == ["img1_x2.png", "img2_x2.png"]
    images = await _images(client)
    assert sorted(images) == ["img1.jpg", "img2.jpg"]  # not switched, marked instead
    assert [u["name"] for u in images["img1.jpg"]["upscales"]] == ["img1_x2.png"]
    restore = await client.post("/api/catalog/images/restore-original", json={"image_ids": ids})
    assert restore.status_code == 403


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


async def test_upscaling_carries_the_vectors_of_the_original(
    client: httpx2.AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import select

    from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
    from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM, ImageClipEmbedding
    from yamm.apps.thumbnail_viewer import manage_api

    pics: Path = client.pics  # type: ignore[attr-defined]
    queued: list[str] = []
    monkeypatch.setattr(manage_api, "queue_analysis", lambda _state: queued.append("x") or [])
    images = await _images(client)
    old = datetime(2020, 1, 1, tzinfo=UTC)
    # img1 was analysed before, img2 not
    session.add(
        ImageEmbedding(
            file_path=str(pics / "img1.jpg"),
            embedding=[0.5] * EMBEDDING_DIM,
            model_name="cnn",
            updated_at=old,
        )
    )
    session.add(
        ImageClipEmbedding(
            image_id=images["img1.jpg"]["id"],
            embedding=[0.25] * CLIP_EMBEDDING_DIM,
            model_name="siglip",
            updated_at=old,
        )
    )
    await session.commit()

    one = await client.post(
        "/api/upscale", json={"image_ids": [images["img1.jpg"]["id"]], "scale": 2}
    )
    assert (await _wait(client, one.json()["id"]))["done"] == 1
    assert queued == []  # nothing to analyse
    copied = await session.scalar(
        select(ImageEmbedding).where(ImageEmbedding.file_path == str(pics / "img1_x2.jpg"))
    )
    assert copied is not None and copied.model_name == "cnn"
    assert copied.updated_at.timestamp() > (pics / "img1_x2.jpg").stat().st_mtime - 1
    clip = await session.get(ImageClipEmbedding, images["img1.jpg"]["id"])
    assert clip is not None and clip.updated_at > old

    two = await client.post(
        "/api/upscale", json={"image_ids": [images["img2.jpg"]["id"]], "scale": 2}
    )
    assert (await _wait(client, two.json()["id"]))["done"] == 1
    assert queued == ["x"]  # the original had no vectors: analysed
