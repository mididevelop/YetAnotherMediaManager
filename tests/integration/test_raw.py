"""Camera RAW files in the catalog: display, folder import, folder watch, Darktable."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import CameraData, DtImage, TextMetadata
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.watch import new_files
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from ..raw import make_dng, require_raw
from .catalog_data import clear_catalog

XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF
 xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<rdf:Description rdf:about="" xmp:Rating="4">
<dc:subject><rdf:Bag><rdf:li>Natur</rdf:li></rdf:Bag></dc:subject>
</rdf:Description></rdf:RDF></x:xmpmeta>"""


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    require_raw()
    await clear_catalog(session)
    root = tmp_path / "media"
    root.mkdir()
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
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


async def _add(session: AsyncSession, path: Path) -> int:
    """Add a catalog entry for ``path`` as the Darktable import leaves one."""
    image = CatalogImage(
        path=str(path), source_path=str(path), folder=str(path.parent), filename=path.name
    )
    session.add(image)
    await session.commit()
    return image.id


async def test_raw_entry_gets_thumbnail_and_display_copy(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    path = make_dng(root / "IMG_0042.DNG", size=(64, 48), preview=(64, 48))
    image_id = await _add(session, path)

    thumb = await client.get(f"/api/catalog/images/{image_id}/thumbnail", params={"size": 256})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"

    url = f"/api/catalog/images/{image_id}/file"
    shown = await client.get(url, params={"display": True})
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    original = await client.get(url)
    assert original.content == path.read_bytes()  # the RAW file itself, e.g. to download


def _kind(client: httpx2.AsyncClient, kind: CatalogKind) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, kind=kind)


async def _import(client: httpx2.AsyncClient, folder: Path) -> dict:
    job = (await client.post("/api/catalog/import/folder", json={"folder": str(folder)})).json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job["result"]
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


def _shoot(folder: Path) -> Path:
    """A RAW file with its XMP sidecar and a plain JPEG next to it."""
    folder.mkdir(parents=True)
    raw = make_dng(folder / "IMG_0001.DNG", size=(64, 48), orientation=6)
    (folder / "IMG_0001.DNG.xmp").write_text(XMP)
    Image.new("RGB", (20, 10), "green").save(folder / "other.jpg")
    return raw


async def test_folder_import_reads_raw_files_in_a_photo_catalog(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    raw = _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (2, 0)
    image = await session.scalar(select(CatalogImage).where(CatalogImage.path == str(raw)))
    assert image is not None and image.media_type == "image"
    assert (image.width, image.height) == (48, 64)
    assert image.taken_at == datetime(2026, 5, 4, 12, 30, 15) and image.taken_source == "exif"
    assert (image.camera_model, image.lens, image.iso) == ("Testcam", "YAMM 50mm F2.8", 400)
    assert image.rating == 4
    page = (await client.get("/api/catalog/images", params={"tags": "Natur"})).json()
    assert [i["filename"] for i in page["images"]] == ["IMG_0001.DNG"]


async def test_folder_import_skips_raw_files_without_the_feature(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.GENERATIVE)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (1, 1)
    names = set(await session.scalars(select(CatalogImage.filename)))
    assert names == {"other.jpg"}


async def test_folder_import_skips_raw_files_without_the_extra(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kind(client, CatalogKind.PHOTO)
    monkeypatch.setattr("yamm.apps.thumbnail_viewer.folder_import.raw_installed", lambda: False)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (1, 1)


async def test_folder_view_lists_raw_files_by_the_catalog_type(
    client: httpx2.AsyncClient,
) -> None:
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    raw = _shoot(folder)

    async def listed() -> tuple[set[str], int]:
        files = (await client.get("/api/images", params={"path": str(folder)})).json()
        dirs = (await client.get("/api/dirs", params={"path": str(client.root)})).json()  # type: ignore[attr-defined]
        return {f["name"] for f in files}, dirs[0]["image_count"]

    _kind(client, CatalogKind.PHOTO)
    assert await listed() == ({"IMG_0001.DNG", "other.jpg"}, 2)
    shown = await client.get("/api/image", params={"path": str(raw), "display": True})
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    exif = (await client.get("/api/exif", params={"path": str(raw)})).json()
    assert exif["camera_model"] == "Testcam"

    _kind(client, CatalogKind.GENERATIVE)
    assert await listed() == ({"other.jpg"}, 1)
    assert (await client.get("/api/thumbnail", params={"path": str(raw)})).status_code == 404


def test_folder_watch_finds_raw_files_only_when_allowed(tmp_path: Path) -> None:
    require_raw()
    raw = make_dng(tmp_path / "a.nef")
    assert new_files(tmp_path, set(), settle=-10) == []
    assert new_files(tmp_path, set(), settle=-10, raw=True) == [raw]


async def test_stats_and_status_report_raw(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/catalog/stats")).json()["raw"] is True
    _kind(client, CatalogKind.PHOTO)
    checks = {c["key"]: c for c in (await client.get("/api/status")).json()["checks"]}
    assert checks["raw"]["level"] == "ok" and "LibRaw" in checks["raw"]["detail"]
    _kind(client, CatalogKind.GENERATIVE)
    checks = {c["key"]: c for c in (await client.get("/api/status")).json()["checks"]}
    assert "raw" not in checks


def _dt(dt_id: int, name: str) -> DtImage:
    path = Path("/photos") / name
    return DtImage(
        id=dt_id,
        film_id=1,
        filename=name,
        version=0,
        source_path=str(path),
        local_path=path,
        width=None,
        height=None,
        taken_at=None,
        imported_at=None,
        changed_at=None,
        rating=0,
        rejected=False,
        color_labels=(),
        camera=CameraData(),
        texts=TextMetadata(),
    )


async def test_darktable_import_skips_raw_images_without_the_feature(
    session: AsyncSession,
) -> None:
    await clear_catalog(session)
    known = DarktableData([_dt(1, "old.nef")], [], [])
    await import_darktable(session, known)  # imported while the catalog had RAW files
    data = DarktableData([_dt(1, "old.nef"), _dt(2, "new.cr3"), _dt(3, "a.jpg")], [], [])
    report = await import_darktable(session, data, raw=False)
    assert (report.images, report.existing_images, report.skipped_raw) == (1, 1, 1)
    assert report.removed == 0
    names = set(await session.scalars(select(CatalogImage.filename)))
    assert names == {"old.nef", "a.jpg"}  # the type deletes nothing
