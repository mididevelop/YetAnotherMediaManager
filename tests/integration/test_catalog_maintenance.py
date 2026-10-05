"""Missing files, maintenance job (file check + thumbnails) and catalog duplicate scans.

Everything runs inside the rolled-back test session: jobs get a session factory that
hands out that very session.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeCNN
from yamm.apps.darktable_manager.models import DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.duplicate_viewer import api as dup_api
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    MissingMode,
    catalog_stats,
    folder_counts,
    image_paths,
    mark_missing,
    search_images,
)
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.sync import DarktableData, sync_catalog
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .test_catalog import _img

pytest.importorskip("numpy")


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def pics(session: AsyncSession, tmp_path: Path) -> Path:
    """Catalog: a1/a2 look alike (FakeCNN: same first letter), b1 differs, c1 is gone."""
    pics = tmp_path / "pics"
    (pics / "sub").mkdir(parents=True)
    Image.new("RGB", (64, 48), "red").save(pics / "a1.jpg")
    Image.new("RGB", (32, 24), "red").save(pics / "sub" / "a2.jpg")
    Image.new("RGB", (64, 48), "blue").save(pics / "b1.jpg")
    images = []
    for dt_id, rel in enumerate(["a1.jpg", "sub/a2.jpg", "b1.jpg", "c1.jpg"], start=1):
        img = _img(dt_id, str((pics / rel).parent))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": Path(rel).name,
            "local_path": pics / rel,
            "source_path": f"C:\\\\pics\\\\{Path(rel).name}",
        }))  # fmt: skip
    tags = complete_hierarchy([DtTag(1, "red"), DtTag(2, "blue")])
    links = [ImageTag(1, 1), ImageTag(2, 1), ImageTag(3, 2), ImageTag(4, 1)]
    await sync_catalog(session, DarktableData(images=[], tags=[], image_tags=[]))
    await sync_catalog(session, DarktableData(images, tags, links))
    return pics


async def _names(session: AsyncSession, f: ImageFilter) -> list[str]:
    return sorted(i.filename for i in (await search_images(session, f)).images)


async def test_missing_flag_filters_and_stats(session: AsyncSession, pics: Path) -> None:
    assert await mark_missing(session, [pics / "c1.jpg"]) == 1
    assert await mark_missing(session, [pics / "c1.jpg"]) == 0  # already flagged

    assert await _names(session, ImageFilter()) == ["a1.jpg", "a2.jpg", "b1.jpg"]
    assert await _names(session, ImageFilter(missing=MissingMode.ONLY)) == ["c1.jpg"]
    assert len(await _names(session, ImageFilter(missing=MissingMode.SHOW))) == 4
    assert (await catalog_stats(session)).missing == 1
    assert sum(f.images for f in await folder_counts(session)) == 3

    paths = await image_paths(session, ImageFilter(tags=("red",)))
    assert paths == sorted([pics / "a1.jpg", pics / "sub" / "a2.jpg"])


async def test_maintenance_flags_files_and_creates_thumbnails(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    progress = await run_maintenance(_factory(session), cache, sizes=(64, 128), workers=2)
    assert (progress.total, progress.checked, progress.missing) == (4, 4, 1)
    assert (progress.newly_missing, progress.thumbnails_created) == (1, 6)
    assert len(list(cache.glob("*.webp"))) == 6

    # second run: nothing new; a restored file loses its flag
    Image.new("RGB", (8, 8)).save(pics / "c1.jpg")
    again = await run_maintenance(_factory(session), cache, sizes=(64,), workers=2)
    assert (again.missing, again.found_again, again.thumbnails_created) == (0, 1, 1)
    assert (await catalog_stats(session)).missing == 0


async def _wait(client: httpx2.AsyncClient, url: str) -> dict:
    for _ in range(300):
        job = (await client.get(url)).json()
        if job["status"] in {"done", "failed"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError(f"job did not finish: {url}")


async def test_thumbnail_viewer_maintenance_api(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(pics,),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/api/catalog/maintenance")).json() is None
        started = await client.post("/api/catalog/maintenance", json={})
        assert started.status_code == 202
        job = await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        assert job["status"] == "done", job["error"]
        assert (job["checked"], job["missing"], job["thumbnails_created"]) == (4, 1, 3)

        page = (await client.get("/api/catalog/images", params={"missing": "only"})).json()
        assert [(i["filename"], i["missing"]) for i in page["images"]] == [("c1.jpg", True)]
        assert (await client.get("/api/catalog/stats")).json()["missing"] == 1
        listing = await client.get("/api/catalog/missing.txt")
        assert listing.text == "C:\\\\pics\\\\c1.jpg\n"


async def test_duplicate_scan_of_catalog_and_trash_marks_missing(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    other = tmp_path / "elsewhere"  # the only configured root: catalog files lie outside
    other.mkdir()
    settings = DuplicateViewerSettings(
        database=test_database,
        roots=(other,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
    )
    app = dup_api.create_app(settings, cnn_factory=FakeCNN)  # type: ignore[arg-type]

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[dup_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        folders = (await client.get("/api/catalog/folders")).json()
        assert sum(f["images"] for f in folders) == 4
        tags = {t["path"]: t["total"] for t in (await client.get("/api/catalog/tags")).json()}
        assert (tags["blue"], tags["red"]) == (1, 3)  # plus the user's own YAMM tags

        assert (await client.post("/api/scan", json={})).status_code == 422
        body = {"catalog": {"tags": ["red"]}}
        started = await client.post("/api/scan", json=body)
        assert started.status_code == 202, started.text
        job = await _wait(client, f"/api/jobs/{started.json()['id']}")
        assert job["status"] == "done", job["error"]
        result = job["result"]
        assert (result["image_count"], result["encoded"]) == (2, 2)  # c1.jpg is gone
        assert result["folder"] == "Katalog: alle Ordner · Tags: red"
        (group,) = result["groups"]
        assert [f["name"] for f in group] == ["a1.jpg", "a2.jpg"]

        # catalog files are served although outside the roots; others are not
        a2 = str(pics / "sub" / "a2.jpg")
        thumb = await client.get("/api/thumbnail", params={"path": a2})
        assert thumb.status_code == 200
        bad = str(pics / "sub" / ".." / "a1.jpg")
        assert (await client.get("/api/thumbnail", params={"path": bad})).status_code == 403
        dirs = (await client.get("/api/dirs")).json()
        assert [d["path"] for d in dirs] == [str(other)]  # catalog folders are not listed

        again = await client.post("/api/scan", json={"catalog": {"folder": str(pics)}})
        job = await _wait(client, f"/api/jobs/{again.json()['id']}")
        assert job["result"]["encoded"] == 1  # only b1.jpg is new; a1/a2 are reused

        trashed = (await client.post("/api/trash", json={"paths": [a2]})).json()
        assert list(trashed["moved"]) == [a2]

    # c1.jpg is gone too, but only a check (maintenance) would notice
    assert await _names(session, ImageFilter(missing=MissingMode.ONLY)) == ["a2.jpg"]
