"""Exchange archives through the API: export job, download, upload, import job."""

import asyncio
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from zipfile import ZipFile

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.exchange import MANIFEST
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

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
    folder = root / "ki"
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
        c.root = root  # type: ignore[attr-defined]
        c.folder = folder  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return {i["path"]: i for i in page["images"]}


async def _catalog(client: httpx2.AsyncClient) -> dict[str, dict]:
    """Import a.jpg (tagged, rated, titled, with an XMP sidecar) and b.png."""
    folder: Path = client.folder  # type: ignore[attr-defined]
    Image.new("RGB", (32, 24), (255, 0, 0)).save(folder / "a.jpg")
    Image.new("RGB", (32, 24), (0, 255, 0)).save(folder / "b.png")
    (folder / "a.jpg.xmp").write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")
    job = await client.post("/api/catalog/import/folder", json={"folder": str(folder)})
    assert (await _wait(client, job.json()))["status"] == "done"
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    images = await _images(client)
    a = images[str(folder / "a.jpg")]["id"]
    await client.post("/api/catalog/tagging", json={"image_ids": [a], "add": ["Tier|Katze"]})
    await client.patch(
        "/api/catalog/images",
        json={"image_ids": [a], "rating": 4, "title": "Rot", "add_labels": [0, 2]},
    )
    return await _images(client)


async def _export(client: httpx2.AsyncClient, ids: list[int]) -> bytes:
    started = await client.post("/api/exchange/export", json={"image_ids": ids})
    assert started.status_code == 202, started.text
    job = await _wait(client, started.json())
    assert job["status"] == "done", job["error"]
    assert job["result"]["images"] == len(ids)
    response = await client.get(f"/api/exchange/export/{job['id']}/file")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    return response.content


async def _import(
    client: httpx2.AsyncClient, archive: bytes, folder: Path, subfolder: str | None
) -> dict:
    uploaded = await client.post("/api/exchange/uploads", params={"name": "x.zip"}, content=archive)
    assert uploaded.status_code == 201, uploaded.text
    body = {"upload": uploaded.json()["upload"], "folder": str(folder), "subfolder": subfolder}
    started = await client.post("/api/exchange/import", json=body)
    assert started.status_code == 202, started.text
    job = await _wait(client, started.json())
    assert job["status"] == "done", job["error"]
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    return job["result"]


async def test_export_packs_files_sidecars_and_catalog_data(client: httpx2.AsyncClient) -> None:
    images = await _catalog(client)
    archive = await _export(client, [i["id"] for i in images.values()])
    with ZipFile(io.BytesIO(archive)) as zf:
        assert {"files/a.jpg", "files/a.jpg.xmp", "files/b.png", MANIFEST} <= set(zf.namelist())
        manifest = json.loads(zf.read(MANIFEST))
    a = next(r for r in manifest["images"] if r["filename"] == "a.jpg")
    assert a["tags"] == ["Tier|Katze"] and a["rating"] == 4 and a["title"] == "Rot"
    assert a["color_labels"] == ["Red", "Green"]
    assert a["archive"]["sidecars"] == ["a.jpg.xmp"]


async def test_export_of_a_filter_packs_its_images(client: httpx2.AsyncClient) -> None:
    await _catalog(client)
    started = await client.post("/api/exchange/export", json={"filter": {"tags": ["Tier|Katze"]}})
    assert started.status_code == 202, started.text
    job = await _wait(client, started.json())
    assert job["status"] == "done", job["error"]
    assert job["result"]["images"] == 1
    archive = (await client.get(f"/api/exchange/export/{job['id']}/file")).content
    with ZipFile(io.BytesIO(archive)) as zf:
        manifest = json.loads(zf.read(MANIFEST))
    assert [r["filename"] for r in manifest["images"]] == ["a.jpg"]


async def test_import_into_a_new_folder_gives_new_images_the_catalog_data(
    client: httpx2.AsyncClient,
) -> None:
    images = await _catalog(client)
    archive = await _export(client, [i["id"] for i in images.values()])
    root: Path = client.root  # type: ignore[attr-defined]
    result = await _import(client, archive, root, "neu")
    assert (result["imported"], result["merged"], result["renamed"]) == (2, 0, 0)
    after = await _images(client)
    copy = after[str(root / "neu" / "a.jpg")]
    assert copy["rating"] == 4 and copy["title"] == "Rot" and copy["color_labels"] == [0, 2]
    assert copy["tags"] == ["Tier|Katze"]
    assert (root / "neu" / "a.jpg.xmp").is_file()
    assert len(after) == 4


async def test_import_over_the_same_files_only_adds_what_is_missing(
    client: httpx2.AsyncClient,
) -> None:
    images = await _catalog(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    archive = await _export(client, [i["id"] for i in images.values()])
    a = images[str(folder / "a.jpg")]["id"]
    await client.patch("/api/catalog/images", json={"image_ids": [a], "rating": 2, "title": ""})
    result = await _import(client, archive, folder, None)
    assert (result["imported"], result["merged"], result["reused_files"]) == (0, 2, 3)
    after = await _images(client)
    assert len(after) == 2
    merged = after[str(folder / "a.jpg")]
    assert merged["rating"] == 2  # kept
    assert merged["title"] == "Rot"  # was empty


async def test_a_taken_name_makes_the_image_take_a_free_one(client: httpx2.AsyncClient) -> None:
    images = await _catalog(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    archive = await _export(client, [images[str(folder / "a.jpg")]["id"]])
    other = client.root / "anderer"  # type: ignore[attr-defined]
    other.mkdir()
    Image.new("RGB", (8, 8), (0, 0, 255)).save(other / "a.jpg")
    result = await _import(client, archive, other, None)
    assert result["renamed"] == 1 and result["imported"] == 1
    assert (other / "a-001.jpg").is_file() and (other / "a-001.jpg.xmp").is_file()
    assert (await _images(client))[str(other / "a-001.jpg")]["rating"] == 4


async def test_uploads_must_be_exchange_archives_and_targets_below_the_roots(
    client: httpx2.AsyncClient, tmp_path: Path
) -> None:
    plain = io.BytesIO()
    with ZipFile(plain, "w") as zf:
        zf.writestr("a.jpg", b"x")
    response = await client.post("/api/exchange/uploads", content=plain.getvalue())
    assert response.status_code == 422 and "Austauscharchiv" in response.text
    images = await _catalog(client)
    archive = await _export(client, [i["id"] for i in images.values()])
    uploaded = (await client.post("/api/exchange/uploads", content=archive)).json()
    outside = {"upload": uploaded["upload"], "folder": str(tmp_path), "subfolder": None}
    assert (await client.post("/api/exchange/import", json=outside)).status_code == 403
    sneaky = {"upload": uploaded["upload"], "folder": str(client.root), "subfolder": ".."}  # type: ignore[attr-defined]
    assert (await client.post("/api/exchange/import", json=sneaky)).status_code == 422
    unknown = {"upload": "0" * 32, "folder": str(client.root), "subfolder": None}  # type: ignore[attr-defined]
    assert (await client.post("/api/exchange/import", json=unknown)).status_code == 404
