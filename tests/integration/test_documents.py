"""PDF and PSD files in the catalog: import, thumbnails, display copy, PSD → JPEG."""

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

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogRemovedFile
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from ..documents import make_pdf, make_psd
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
    folder = root / "docs"
    folder.mkdir(parents=True)
    Image.new("RGB", (20, 10), "blue").save(folder / "photo.png")
    make_psd(folder / "layout.psd", (40, 30), (200, 30, 30, 255))
    (folder / "layout.psd.xmp").write_text("<x/>")
    make_pdf(folder / "manual.pdf", pages=3, size=(300, 200))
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
    folder = str(client.folder)  # type: ignore[attr-defined]
    job = await client.post("/api/catalog/import/folder", json={"folder": folder})
    await _wait(client, job.json())
    return await _images(client)


async def _convert(client: httpx2.AsyncClient, ids: list[int], **options: object) -> dict:
    response = await client.post("/api/files/convert", json={"image_ids": ids, **options})
    assert response.status_code == 202, response.text
    return await _wait(client, response.json())


async def test_import_reads_pdf_and_psd(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    assert set(images) == {"photo.png", "layout.psd", "manual.pdf"}
    psd, pdf = images["layout.psd"], images["manual.pdf"]
    assert psd["media_type"] == "image" and (psd["width"], psd["height"]) == (40, 30)
    assert pdf["media_type"] == "pdf"
    # the first page at 150 dpi (300 × 200 points)
    assert (pdf["width"], pdf["height"]) == (625, 417)
    assert pdf["taken_source"] == "pdf" and pdf["file_size"] > 0

    async def names(**params: object) -> set[str]:
        page = (await client.get("/api/catalog/images", params=params)).json()
        return {i["filename"] for i in page["images"]}

    assert await names(media="pdf") == {"manual.pdf"}
    assert await names(media="image") == {"photo.png", "layout.psd"}


async def test_thumbnails_and_display_copy(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    for name in ("layout.psd", "manual.pdf"):
        url = f"/api/catalog/images/{images[name]['id']}/thumbnail"
        thumb = await client.get(url, params={"size": 256})
        assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
    psd = f"/api/catalog/images/{images['layout.psd']['id']}/file"
    shown = await client.get(psd, params={"display": True})
    assert shown.headers["content-type"] == "image/webp"
    assert (await client.get(psd)).content.startswith(b"8BPS")
    pdf = await client.get(f"/api/catalog/images/{images['manual.pdf']['id']}/file")
    assert pdf.headers["content-type"] == "application/pdf"
    png = f"/api/catalog/images/{images['photo.png']['id']}/file"
    assert (await client.get(png, params={"display": True})).headers["content-type"] == "image/png"


async def test_folder_view_lists_and_shows_them(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    files = (await client.get("/api/images", params={"path": str(folder)})).json()
    assert {f["name"] for f in files} == {"photo.png", "layout.psd", "manual.pdf"}
    shown = await client.get(
        "/api/image", params={"path": str(folder / "layout.psd"), "display": True}
    )
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    thumb = await client.get("/api/thumbnail", params={"path": str(folder / "manual.pdf")})
    assert thumb.status_code == 200


async def test_pdf_and_psd_cannot_be_upscaled(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    for name in ("layout.psd", "manual.pdf"):
        response = await client.post("/api/upscale", json={"image_ids": [images[name]["id"]]})
        assert response.status_code == 422 and name in response.json()["detail"]


async def test_convert_psd_keeps_the_catalog_data(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    psd = images["layout.psd"]
    await client.patch("/api/catalog/images", json={"image_ids": [psd["id"]], "rating": 4})
    job = await _convert(client, [psd["id"], images["photo.png"]["id"]])
    result = job["result"]
    assert (result["converted"], result["skipped"], result["failed"]) == (1, 1, {})
    after = (await _images(client))["layout.jpeg"]
    assert after["id"] == psd["id"] and after["rating"] == 4
    assert after["media_type"] == "image" and (after["width"], after["height"]) == (40, 30)
    with Image.open(folder / "layout.jpeg") as jpeg:
        assert jpeg.format == "JPEG" and jpeg.mode == "RGB"
    # the PSD stays, the folder watch leaves it out
    assert (folder / "layout.psd").is_file()
    removed = await session.scalars(select(CatalogRemovedFile.path))
    assert str(folder / "layout.psd") in set(removed)


async def test_convert_can_trash_the_psd(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    folder: Path = client.folder  # type: ignore[attr-defined]
    job = await _convert(client, [images["layout.psd"]["id"]], trash=True)
    assert job["result"]["trashed"] == 1
    assert not (folder / "layout.psd").exists() and not (folder / "layout.psd.xmp").exists()
    trashed = sorted(p.name for p in client.trash.rglob("*") if p.is_file())  # type: ignore[attr-defined]
    assert trashed == ["layout.psd", "layout.psd.xmp"]


async def test_convert_does_not_overwrite_a_jpeg(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    Image.new("RGB", (5, 5), "white").save(folder / "layout.jpeg")
    images = await _import(client)
    await _convert(client, [images["layout.psd"]["id"]])
    assert "layout_1.jpeg" in await _images(client)
    with Image.open(folder / "layout.jpeg") as kept:
        assert kept.size == (5, 5)


async def test_convert_is_refused_with_file_protection(client: httpx2.AsyncClient) -> None:
    images = await _import(client)
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, protect_files=True)
    response = await client.post(
        "/api/files/convert", json={"image_ids": [images["layout.psd"]["id"]]}
    )
    assert response.status_code == 403
