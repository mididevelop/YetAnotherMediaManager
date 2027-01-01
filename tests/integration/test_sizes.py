"""File sizes in the catalog: import, filter, order, totals and measuring them later."""

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import catalog_api
from yamm.apps.thumbnail_viewer.folder_import import import_folder
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.sizes import any_unsized, measure_files, refresh_sizes
from yamm.shared.database import DatabaseSettings
from yamm.shared.files import file_sizes

from .catalog_data import clear_catalog

#: file → bytes added behind the picture
FILES = {"small.png": 0, "medium.png": 5_000, "large.png": 50_000}


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def folder(session: AsyncSession, tmp_path: Path) -> Path:
    """Import three images of different sizes."""
    await clear_catalog(session)
    folder = tmp_path / "media" / "pics"
    folder.mkdir(parents=True)
    for name, extra in FILES.items():
        Image.new("RGB", (20, 10), "blue").save(folder / name)
        with (folder / name).open("ab") as file:
            file.write(b"\0" * extra)
    await import_folder(_factory(session), folder)
    return folder


@pytest.fixture
async def client(
    session: AsyncSession, folder: Path, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database, roots=(folder.parent,), cache_dir=tmp_path / "cache"
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _stored(session: AsyncSession) -> dict[str, int | None]:
    rows = await session.execute(select(CatalogImage.filename, CatalogImage.file_size))
    return {name: size for name, size in rows}


def _on_disk(folder: Path) -> dict[str, int]:
    return {name: (folder / name).stat().st_size for name in FILES}


async def test_the_largest_files_come_first_with_their_sum(
    client: httpx2.AsyncClient, folder: Path
) -> None:
    sizes = _on_disk(folder)
    page = (await client.post("/api/catalog/images", json={"order": "size"})).json()
    assert [i["filename"] for i in page["images"]] == ["large.png", "medium.png", "small.png"]
    assert (page["total"], page["total_size"], page["unsized"]) == (3, sum(sizes.values()), 0)
    following = await client.get("/api/catalog/images", params={"order": "size", "count": False})
    assert following.json()["total_size"] is None


async def test_both_bounds_of_the_size_count(client: httpx2.AsyncClient, folder: Path) -> None:
    sizes = _on_disk(folder)

    async def names(**bounds: int) -> list[str]:
        by_body = await client.post("/api/catalog/images", json={"filter": bounds, "order": "size"})
        by_query = await client.get("/api/catalog/images", params={**bounds, "order": "size"})
        assert by_body.json() == by_query.json()
        return [i["filename"] for i in by_body.json()["images"]]

    assert await names(size_from=sizes["medium.png"]) == ["large.png", "medium.png"]
    assert await names(size_from=sizes["medium.png"] + 1) == ["large.png"]
    assert await names(size_to=sizes["medium.png"]) == ["medium.png", "small.png"]
    assert await names(size_from=sizes["large.png"] + 1) == []
    bad = await client.get("/api/catalog/images", params={"size_from": -1})
    assert bad.status_code == 422


async def test_images_without_a_size_come_last_until_measured(
    client: httpx2.AsyncClient, session: AsyncSession, folder: Path
) -> None:
    await session.execute(
        update(CatalogImage).where(CatalogImage.filename == "large.png").values(file_size=None)
    )
    page = (await client.post("/api/catalog/images", json={"order": "size"})).json()
    assert [i["filename"] for i in page["images"]][-1] == "large.png"
    assert page["unsized"] == 1
    assert await any_unsized(session)
    progress = await measure_files(_factory(session))
    assert (progress.total, progress.checked, progress.failed) == (1, 1, 0)
    assert await _stored(session) == _on_disk(folder)
    assert not await any_unsized(session)


async def test_pages_ask_the_drive_only_for_unmeasured_files(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await session.execute(
        update(CatalogImage).where(CatalogImage.filename == "large.png").values(file_size=None)
    )
    asked: list[Path] = []

    def measured(paths: Iterable[Path]) -> dict[Path, int]:
        asked.extend(paths)
        return file_sizes(asked)

    monkeypatch.setattr(catalog_api, "file_sizes", measured)
    page = (await client.post("/api/catalog/images", json={})).json()
    assert {i["filename"]: i["file_size"] for i in page["images"]} == _on_disk(folder)
    assert asked == [folder / "large.png"]


async def test_measuring_skips_files_that_are_gone(session: AsyncSession, folder: Path) -> None:
    await session.execute(update(CatalogImage).values(file_size=None))
    (folder / "small.png").unlink()
    progress = await measure_files(_factory(session))
    assert (progress.checked, progress.failed) == (3, 1)
    assert (await _stored(session))["small.png"] is None


async def test_the_check_and_a_refresh_notice_changed_files(
    session: AsyncSession, folder: Path, tmp_path: Path
) -> None:
    with (folder / "small.png").open("ab") as file:
        file.write(b"\0" * 9_999)
    await run_maintenance(_factory(session), tmp_path / "c", "db", sizes=())
    assert await _stored(session) == _on_disk(folder)
    with (folder / "small.png").open("ab") as file:
        file.write(b"\0")
    assert await refresh_sizes(session, [folder / "small.png"]) == 1
    assert await refresh_sizes(session, [folder / "small.png"]) == 0
    assert await _stored(session) == _on_disk(folder)
