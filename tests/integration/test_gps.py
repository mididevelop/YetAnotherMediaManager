"""Where images were taken (``specs/gps.md``): import, map, set by hand, undo, exports."""

import asyncio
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

from yamm.apps.darktable_manager.models import DtImage
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.models import GPS_DARKTABLE, GPS_EXIF, GPS_USER, CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, render_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings
from yamm.shared.geo import GeoPoint
from yamm.shared.geonames import GpsSettings

from .catalog_data import clear_catalog, load_catalog

R = TiffImagePlugin.IFDRational
MUNICH = GeoPoint(48.137, 11.575, 520.0)


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _gps_photo(path: Path) -> None:
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (R(48), R(8), R(132, 10))
    gps[3], gps[4] = "E", (R(11), R(34), R(30))
    gps[5], gps[6] = b"\x00", R(520)
    Image.new("RGB", (30, 20)).save(path, exif=exif)


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    folder = tmp_path / "media" / "trip"
    folder.mkdir(parents=True)
    _gps_photo(folder / "gps.jpg")
    Image.new("RGB", (30, 20)).save(folder / "plain.jpg")
    Image.new("RGB", (30, 20)).save(folder / "tagged.jpg")
    (folder / "tagged.jpg.xmp").write_bytes(
        render_sidecar(XmpMetadata(location=GeoPoint(52.52, 13.405)))
    )
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path / "media",),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            gps=GpsSettings(geonames_dir=tmp_path / "geonames"),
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
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _images(client: httpx2.AsyncClient) -> dict[str, dict]:
    page = (await client.get("/api/catalog/images")).json()
    return {i["filename"]: i for i in page["images"]}


async def test_import_reads_the_position_from_exif_and_sidecar(
    client: httpx2.AsyncClient,
) -> None:
    images = await _images(client)
    assert images["gps.jpg"]["location"] == {
        "latitude": pytest.approx(48.137),
        "longitude": pytest.approx(11.575),
        "altitude": 520.0,
        "source": GPS_EXIF,
    }
    assert images["tagged.jpg"]["location"]["latitude"] == pytest.approx(52.52)
    assert images["plain.jpg"]["location"] is None

    exported = (await client.post("/api/catalog/export/json", json={"filter": {}})).json()
    record = {i["filename"]: i for i in exported["images"]}
    assert record["gps.jpg"]["location"]["longitude"] == pytest.approx(11.575)
    assert record["plain.jpg"]["location"] is None

    status = (await client.get("/api/gps/status")).json()
    assert status["offered"] and status["located"] == 2
    assert status["geonames"] == {
        "available": False,
        "places": 0,
        "attribution": "Ortsnamen: GeoNames (CC BY 4.0)",
    }
    assert (await client.get("/api/gps/place", params={"lat": 48.1, "lon": 11.5})).json() is None


async def test_map_points_follow_the_filter_and_give_paths(client: httpx2.AsyncClient) -> None:
    images = await _images(client)
    points = (await client.post("/api/gps/points", json={"filter": {}})).json()
    assert points["truncated"] is False
    by_id = {p[0]: p[1:] for p in points["points"]}
    assert set(by_id) == {images["gps.jpg"]["id"], images["tagged.jpg"]["id"]}
    only = (await client.post("/api/gps/points", json={"filter": {"filename": "gps"}})).json()[
        "points"
    ]
    assert [p[0] for p in only] == [images["gps.jpg"]["id"]]
    paths = (
        await client.post("/api/gps/paths", json={"image_ids": [images["gps.jpg"]["id"]]})
    ).json()
    assert [Path(p).name for p in paths["paths"]] == ["gps.jpg"]


async def test_parse_coordinates(client: httpx2.AsyncClient) -> None:
    ok = await client.post("/api/gps/parse", json={"text": "48°8'13.2\"N 11°34'30\"E"})
    assert ok.json() == {
        "latitude": pytest.approx(48.137),
        "longitude": pytest.approx(11.575),
        "altitude": None,
    }
    bad = await client.post("/api/gps/parse", json={"text": "irgendwo"})
    assert bad.status_code == 422 and "Koordinaten" in bad.json()["detail"]


async def test_set_remove_and_undo_a_position(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    images = await _images(client)
    plain, gps = images["plain.jpg"]["id"], images["gps.jpg"]["id"]
    put = await client.put(
        "/api/gps/location",
        params={"undo_group": "place1"},
        json={"image_ids": [plain, gps], "latitude": 47.0, "longitude": 8.0},
    )
    assert put.status_code == 200, put.text
    assert put.json() == {
        "image_ids": sorted([plain, gps]),
        "position": {"latitude": 47.0, "longitude": 8.0, "altitude": None},
    }
    images = await _images(client)
    assert images["plain.jpg"]["location"]["source"] == GPS_USER
    history = (await client.get("/api/catalog/undo")).json()
    assert history[0]["label"] == "Ort" and history[0]["images"] == 2

    undone = (await client.post("/api/catalog/undo/group/place1")).json()
    assert (undone["restored"], undone["skipped"]) == (2, 0)
    images = await _images(client)
    assert images["plain.jpg"]["location"] is None
    assert images["gps.jpg"]["location"]["source"] == GPS_EXIF
    assert images["gps.jpg"]["location"]["altitude"] == 520.0

    # removed by hand: neither the catalog check nor Darktable bring it back
    removed = await client.put("/api/gps/location", json={"image_ids": [gps]})
    assert removed.json()["position"] is None
    progress = await run_maintenance(_factory(session), tmp_path / "c2", "x", sizes=())
    assert progress.located == 0
    row = await session.get(CatalogImage, gps, populate_existing=True)
    assert row is not None and (row.gps_latitude, row.gps_source) == (None, GPS_USER)


async def test_a_position_changed_since_is_not_taken_back(client: httpx2.AsyncClient) -> None:
    gps = (await _images(client))["gps.jpg"]["id"]
    body = {"image_ids": [gps], "latitude": 47.0, "longitude": 8.0}
    await client.put("/api/gps/location", params={"undo_group": "first"}, json=body)
    await client.put("/api/gps/location", json=body | {"latitude": 47.0, "longitude": 9.0})
    undone = (await client.post("/api/catalog/undo/group/first")).json()
    assert (undone["restored"], undone["skipped"]) == (0, 1)
    location = (await _images(client))["gps.jpg"]["location"]
    assert (location["latitude"], location["longitude"]) == (47.0, 9.0)  # kept whole


async def test_other_catalog_types_refuse_setting(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    gps = (await _images(client))["gps.jpg"]["id"]
    bad = await client.put("/api/gps/location", json={"image_ids": [gps], "latitude": 1.0})
    assert bad.status_code == 422
    state.context.catalog = replace(state.catalog, kind=CatalogKind.GENERATIVE)
    refused = await client.put(
        "/api/gps/location", json={"image_ids": [gps], "latitude": 1.0, "longitude": 2.0}
    )
    assert refused.status_code == 403
    assert (await client.post("/api/gps/geonames")).status_code == 403
    assert (await client.get("/api/gps/status")).json()["offered"] is False
    # reading stays allowed
    assert (await client.post("/api/gps/points", json={})).status_code == 200
    assert (await _images(client))["gps.jpg"]["location"] is not None


async def test_catalog_check_reads_positions_once(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    # as if imported before positions were read
    await session.execute(
        update(CatalogImage).values(
            gps_latitude=None, gps_longitude=None, gps_altitude=None, gps_source=None
        )
    )
    cache = tmp_path / "check"
    progress = await run_maintenance(_factory(session), cache, "x", sizes=())
    assert progress.located == 1  # the EXIF one; a sidecar's is read by the import only
    rows = {
        r.filename: r
        for r in await session.scalars(
            select(CatalogImage).execution_options(populate_existing=True)
        )
    }
    assert rows["gps.jpg"].gps_source == GPS_EXIF
    assert rows["gps.jpg"].gps_latitude == pytest.approx(48.137)
    await session.execute(
        update(CatalogImage).values(gps_latitude=None, gps_longitude=None, gps_source=None)
    )
    again = await run_maintenance(_factory(session), cache, "x", sizes=())
    assert again.located == 0  # once per catalog


def _dt_image(dt_id: int, location: GeoPoint | None) -> DtImage:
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
        location=location,
    )


async def test_darktable_geotags_fill_only_unread_positions(session: AsyncSession) -> None:
    await load_catalog(session, DarktableData([_dt_image(1, MUNICH), _dt_image(2, None)], [], []))
    rows = {r.darktable_id: r for r in await session.scalars(select(CatalogImage))}
    assert (rows[1].gps_latitude, rows[1].gps_source) == (48.137, GPS_DARKTABLE)
    assert rows[2].gps_source is None
    # removed by hand in YAMM; Darktable got a geotag for image 2 meanwhile
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.darktable_id == 1)
        .values(gps_latitude=None, gps_longitude=None, gps_altitude=None, gps_source=GPS_USER)
    )
    report = await import_darktable(
        session, DarktableData([_dt_image(1, MUNICH), _dt_image(2, GeoPoint(1.5, 2.5))], [], [])
    )
    assert report.filled == 1
    rows = {
        r.darktable_id: r
        for r in await session.scalars(
            select(CatalogImage).execution_options(populate_existing=True)
        )
    }
    assert rows[1].gps_latitude is None
    assert (rows[2].gps_latitude, rows[2].gps_source) == (1.5, GPS_DARKTABLE)
