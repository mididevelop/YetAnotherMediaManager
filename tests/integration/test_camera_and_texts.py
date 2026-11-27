"""Camera/exposure data and descriptive fields: Darktable, EXIF, XMP, filters, exports."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from PIL import Image, TiffImagePlugin
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import CameraData, DtImage, TextMetadata
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.folder_import import _FileMeta, _store
from yamm.apps.thumbnail_viewer.models import MEDIA_VIDEO, CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar, render_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog, load_catalog

SONY = CameraData("SONY", "ILCE-5000", "E 55-210mm", 0.004, 6.3, 100, 145.0)


def _dt_image(dt_id: int, camera: CameraData, texts: TextMetadata) -> DtImage:
    path = Path(f"/photos/{dt_id}.jpg")
    return DtImage(
        id=dt_id,
        film_id=1,
        filename=path.name,
        version=0,
        source_path=str(path),
        local_path=path,
        width=None,
        height=None,
        taken_at=datetime(2025, 2, 16),
        imported_at=None,
        changed_at=None,
        rating=0,
        rejected=False,
        color_labels=(),
        camera=camera,
        texts=texts,
    )


async def test_darktable_import_and_refill_keeps_yamm_edits(session: AsyncSession) -> None:
    first = _dt_image(1, SONY, TextMetadata(title="Sunset", creator="Midi"))
    bare = _dt_image(2, CameraData(), TextMetadata())
    await load_catalog(session, DarktableData([first, bare], [], []))
    image = await session.scalar(select(CatalogImage).where(CatalogImage.darktable_id == 1))
    assert image is not None
    assert (image.camera_model, image.aperture, image.iso, image.title) == (
        "ILCE-5000",
        6.3,
        100,
        "Sunset",
    )

    # edits in YAMM: title cleared, creator changed; Darktable got more data meanwhile
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.darktable_id == 1)
        .values(title="", creator="Ich", rights=None)
    )
    richer = replace(first, texts=TextMetadata(title="Sunset", creator="Midi", rights="CC-BY"))
    later = replace(bare, camera=SONY)
    report = await import_darktable(session, DarktableData([richer, later], [], []))
    assert (report.images, report.filled) == (0, 2)
    rows = {
        r.darktable_id: r
        for r in (
            await session.scalars(select(CatalogImage).execution_options(populate_existing=True))
        )
    }
    assert (rows[1].title, rows[1].creator, rows[1].rights) == ("", "Ich", "CC-BY")
    assert rows[2].camera_model == "ILCE-5000"


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _photo(path: Path) -> None:
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    exif[0x0110] = "EOS R5"
    ifd = exif.get_ifd(0x8769)
    ifd[0x829A] = TiffImagePlugin.IFDRational(1, 500)
    ifd[0x829D] = TiffImagePlugin.IFDRational(28, 10)
    ifd[0x8827] = 400
    ifd[0x920A] = TiffImagePlugin.IFDRational(85, 1)
    ifd[0xA434] = "RF 85mm F2"
    Image.new("RGB", (30, 20)).save(path, exif=exif)


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    folder = tmp_path / "media" / "shoot"
    folder.mkdir(parents=True)
    _photo(folder / "photo.jpg")
    Image.new("RGB", (30, 20)).save(folder / "plain.png")
    (folder / "photo.jpg.xmp").write_bytes(
        render_sidecar(XmpMetadata(title="Porträt", rights="© Midi", notes="Probe"))
    )
    (folder / "plain.json").write_text(json.dumps({"filename": "plain.png", "prompt": "a cat"}))
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path / "media",),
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
        job = (await c.post("/api/catalog/import/folder", json={"folder": str(folder)})).json()
        for _ in range(500):
            job = (await c.get(f"/api/catalog/jobs/{job['id']}")).json()
            if job["status"] in {"done", "failed"}:
                break
            await asyncio.sleep(0.02)
        assert job["status"] == "done", job["error"]
        c.folder = folder  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _images(client: httpx2.AsyncClient, **params: object) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images", params=params)).json()
    return {i["filename"]: i for i in page["images"]}


async def test_folder_import_reads_exif_camera_and_sidecar_texts(
    client: httpx2.AsyncClient,
) -> None:
    photo = (await _images(client))["photo.jpg"]
    assert (photo["camera_maker"], photo["camera_model"], photo["lens"]) == (
        "Canon",
        "EOS R5",
        "RF 85mm F2",
    )
    assert (photo["exposure_time"], photo["aperture"], photo["iso"], photo["focal_length"]) == (
        0.002,
        2.8,
        400,
        85.0,
    )
    assert (photo["title"], photo["rights"], photo["notes"]) == ("Porträt", "© Midi", "Probe")

    cameras = (await client.get("/api/catalog/cameras")).json()
    assert cameras == {
        "cameras": [{"name": "EOS R5", "maker": "Canon", "images": 1}],
        "lenses": [{"name": "RF 85mm F2", "maker": None, "images": 1}],
        "ranges": {
            "focal": {"min": 85.0, "max": 85.0},
            "aperture": {"min": 2.8, "max": 2.8},
            "iso": {"min": 400.0, "max": 400.0},
            "exposure": {"min": 0.002, "max": 0.002},
        },
    }
    assert set(await _images(client, camera="EOS R5")) == {"photo.jpg"}
    assert set(await _images(client, lens="RF 85mm F2")) == {"photo.jpg"}
    assert set(await _images(client, filename="porträt")) == {"photo.jpg"}  # title search


async def test_exports_and_paste_carry_the_fields(client: httpx2.AsyncClient) -> None:
    images = await _images(client)
    photo, plain = images["photo.jpg"]["id"], images["plain.png"]["id"]
    await client.patch(
        "/api/catalog/images", json={"image_ids": [photo], "description": "Studio, Blitz"}
    )
    pasted = await client.post(
        "/api/catalog/images/paste",
        json={"image_ids": [plain], "texts": {"title": "Porträt", "rights": "© Midi"}},
    )
    assert pasted.json()["images"][str(plain)]["title"] == "Porträt"

    exported = (await client.post("/api/catalog/export/json", json={"filter": {}})).json()
    record = {i["filename"]: i for i in exported["images"]}
    assert record["photo.jpg"]["camera"]["camera_model"] == "EOS R5"
    assert record["photo.jpg"]["description"] == "Studio, Blitz"
    assert record["plain.png"]["rights"] == "© Midi"

    job = (await client.post("/api/catalog/export/xmp", json={"filter": {}})).json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] == "done":
            break
        await asyncio.sleep(0.02)
    folder = client.folder  # type: ignore[attr-defined]
    photo_xmp, plain_xmp = read_sidecar(folder / "photo.jpg"), read_sidecar(folder / "plain.png")
    assert photo_xmp is not None and plain_xmp is not None
    # an own description wins over a prompt; without one the prompt is written
    assert (photo_xmp.description, photo_xmp.title, photo_xmp.notes) == (
        "Studio, Blitz",
        "Porträt",
        "Probe",
    )
    assert (plain_xmp.description, plain_xmp.title, plain_xmp.rights) == (
        "a cat",
        "Porträt",
        "© Midi",
    )


async def test_chunk_of_image_and_video_inserts_in_one_statement(
    session: AsyncSession, tmp_path: Path
) -> None:
    """A video has no EXIF data; its row must still carry every camera column."""
    await clear_catalog(session)
    photo = _FileMeta(tmp_path / "photo.jpg", 10, 10, camera={"camera_maker": "SONY", "iso": 100})
    video = _FileMeta(tmp_path / "clip.mp4", 64, 48, media_type=MEDIA_VIDEO, duration=2.0)
    await _store(session, [photo, video])
    rows = (await session.execute(select(CatalogImage))).scalars().all()
    makers = {row.filename: row.camera_maker for row in rows}
    assert makers == {"photo.jpg": "SONY", "clip.mp4": None}


@pytest.mark.parametrize(
    ("bounds", "found"),
    [
        ({}, {"photo.jpg", "plain.png"}),
        # inclusive bounds
        ({"focal_from": 85, "focal_to": 85}, {"photo.jpg"}),
        ({"aperture_from": 2.8}, {"photo.jpg"}),
        ({"aperture_to": 2.8}, {"photo.jpg"}),
        ({"iso_from": 400, "iso_to": 400}, {"photo.jpg"}),
        ({"exposure_from": 0.002, "exposure_to": 0.002}, {"photo.jpg"}),
        # outside the range
        ({"focal_from": 86}, set()),
        ({"aperture_to": 2.7}, set()),
        ({"iso_to": 399}, set()),
        ({"exposure_from": 1 / 250}, set()),
        # open bounds still drop the image without a value (plain.png has no EXIF)
        ({"iso_from": 0}, {"photo.jpg"}),
    ],
)
async def test_shot_ranges(
    client: httpx2.AsyncClient, bounds: dict[str, float], found: set[str]
) -> None:
    assert set(await _images(client, **bounds)) == found
    body = {"filter": {"missing": "show", **bounds}}
    page = (await client.post("/api/catalog/images", json=body)).json()
    assert {i["filename"] for i in page["images"]} == found


async def test_shot_ranges_reject_negative_bounds(client: httpx2.AsyncClient) -> None:
    body = {"filter": {"iso_from": -1}}
    assert (await client.post("/api/catalog/images", json=body)).status_code == 422
    assert (await client.get("/api/catalog/images", params={"focal_to": -1})).status_code == 422
