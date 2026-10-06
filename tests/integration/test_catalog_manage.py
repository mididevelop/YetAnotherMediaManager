"""Catalog management API: edit metadata, import folders, export JSON and XMP."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar, render_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _jpeg(path: Path, taken: str | None = None, size: tuple[int, int] = (40, 30)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[36867] = taken
    Image.new("RGB", size, "green").save(path, exif=exif)


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _jpeg(root / "2024" / "a.jpg", "2024:05:06 07:08:09")
    _jpeg(root / "2024" / "b.jpg", size=(80, 60))
    _jpeg(root / "2024" / "deep" / "c.jpg")
    (root / "2024" / "broken.jpg").write_bytes(b"no image")
    # written by another DAM tool: rating, label and tags come along
    (root / "2024" / "b.xmp").write_bytes(
        render_sidecar(XmpMetadata(rating=4, color_labels=(2,), tags=("Ort|Berg", "darktable|x")))
    )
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
        yield c
    # queued follow-up jobs (check + thumbnails) still use the session: let them finish
    await app.state.yamm.jobs.wait_idle()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _import(client: httpx2.AsyncClient, folder: Path, recursive: bool = True) -> dict:
    started = await client.post(
        "/api/catalog/import/folder", json={"folder": str(folder), "recursive": recursive}
    )
    assert started.status_code == 202, started.text
    return await _wait(client, started.json())


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"rejected": True})).json()
    return {i["filename"]: i for i in page["images"]}


async def test_folder_import_reads_exif_and_sidecars(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    job = await _import(client, root / "2024", recursive=False)
    result = job["result"]
    assert (result["imported"], result["failed"], result["with_sidecar"]) == (2, 1, 1)

    images = await _images(client)
    assert set(images) == {"a.jpg", "b.jpg"}
    assert images["a.jpg"]["taken_at"] == "2024-05-06T07:08:09"
    assert (images["b.jpg"]["width"], images["b.jpg"]["rating"]) == (80, 4)
    assert images["b.jpg"]["color_labels"] == [2]
    assert images["b.jpg"]["tags"] == ["Ort|Berg"]  # darktable|… dropped

    again = await _import(client, root)  # recursive: only c.jpg is new
    assert (again["result"]["imported"], again["result"]["already_known"]) == (1, 2)
    assert (await client.get("/api/catalog/maintenance")).json() is not None  # queued

    outside = await client.post("/api/catalog/import/folder", json={"folder": "/etc"})
    assert outside.status_code == 403


async def test_edit_metadata(client: httpx2.AsyncClient) -> None:
    await _import(client, client.root)  # type: ignore[attr-defined]
    ids = {name: i["id"] for name, i in (await _images(client)).items()}

    changed = await client.patch(
        "/api/catalog/images",
        json={"image_ids": [ids["a.jpg"], ids["b.jpg"]], "rating": 5, "add_labels": [0, 3]},
    )
    assert changed.status_code == 200
    meta = changed.json()[str(ids["b.jpg"])]
    assert (meta["rating"], meta["rejected"], meta["color_labels"]) == (5, False, [0, 2, 3])
    await client.patch(
        "/api/catalog/images",
        json={"image_ids": [ids["b.jpg"]], "rejected": True, "remove_labels": [2]},
    )
    images = await _images(client)
    assert (images["b.jpg"]["rejected"], images["b.jpg"]["color_labels"]) == (True, [0, 3])
    hidden = (await client.get("/api/catalog/images")).json()["images"]
    assert "b.jpg" not in {i["filename"] for i in hidden}  # rejected hidden by default

    # text fields: set, searchable, cleared to "" (kept as cleared)
    texts = {"title": " Sonnenuntergang ", "creator": "Midi", "notes": "für den Kalender"}
    changed = await client.patch("/api/catalog/images", json={"image_ids": [ids["a.jpg"]], **texts})
    meta = changed.json()[str(ids["a.jpg"])]
    assert (meta["title"], meta["creator"], meta["description"]) == (
        "Sonnenuntergang",
        "Midi",
        None,
    )
    found = (await client.get("/api/catalog/images", params={"filename": "kalender"})).json()
    assert [i["filename"] for i in found["images"]] == ["a.jpg"]
    cleared = await client.patch(
        "/api/catalog/images", json={"image_ids": [ids["a.jpg"]], "title": ""}
    )
    assert cleared.json()[str(ids["a.jpg"])]["title"] == ""
    assert (await _images(client))["a.jpg"]["creator"] == "Midi"

    for body in (
        {"image_ids": [ids["a.jpg"]]},
        {"image_ids": [ids["a.jpg"]], "add_labels": [7]},
        {"image_ids": [ids["a.jpg"]], "title": "x" * 10_001},
        {"image_ids": [999_999_999], "rating": 1},
        {"image_ids": [ids["a.jpg"]], "rating": 6},
    ):
        assert (await client.patch("/api/catalog/images", json=body)).status_code == 422


async def test_export_json_and_xmp_round_trip(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    await _import(client, root)
    ids = {name: i["id"] for name, i in (await _images(client)).items()}
    await client.patch(
        "/api/catalog/images", json={"image_ids": [ids["c.jpg"]], "rating": 2, "add_labels": [4]}
    )
    await client.post(
        "/api/catalog/tagging", json={"image_ids": [ids["c.jpg"]], "add": ["Ort|Tal"]}
    )

    by_filter = await client.post(
        "/api/catalog/export/json", json={"filter": {"tags": ["Ort"], "rejected": True}}
    )
    assert by_filter.status_code == 200
    assert "attachment" in by_filter.headers["content-disposition"]
    document = by_filter.json()
    assert (document["format"], document["count"]) == ("yamm-catalog-export", 2)
    record = next(r for r in document["images"] if r["filename"] == "c.jpg")
    assert (record["rating"], record["color_labels"]) == (2, ["Purple"])
    assert record["tags"] == ["Ort|Tal"]
    selection = (
        await client.post("/api/catalog/export/json", json={"image_ids": [ids["a.jpg"]]})
    ).json()
    assert [r["filename"] for r in selection["images"]] == ["a.jpg"]
    assert (await client.post("/api/catalog/export/json", json={})).status_code == 422

    started = await client.post("/api/catalog/export/xmp", json={"filter": {"rejected": True}})
    job = await _wait(client, started.json())
    assert (job["result"]["written"], job["result"]["failed"]) == (3, 0)
    assert read_sidecar(root / "2024" / "deep" / "c.jpg") == XmpMetadata(
        rating=2, color_labels=(4,), tags=("Ort|Tal",)
    )

    # round trip: an empty catalog gets everything back from the sidecars
    await clear_catalog(session)
    await _import(client, root)
    images = await _images(client)
    assert (images["c.jpg"]["rating"], images["c.jpg"]["color_labels"]) == (2, [4])
    assert images["c.jpg"]["tags"] == ["Ort|Tal"]
    assert images["b.jpg"]["tags"] == ["Ort|Berg"]
