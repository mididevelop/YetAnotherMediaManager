"""Albums: collections with a fixed order of images (``specs/alben.md``)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import albums
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.pairing import join_pair
from yamm.apps.thumbnail_viewer.relocate import relocate
from yamm.apps.thumbnail_viewer.series import create_series
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img

URL = "/api/catalog/collections"


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    images = [_img(n, "/pics", rating=n) for n in (1, 2, 3, 4, 5)]
    await load_catalog(session, DarktableData(images, [], []))
    app = create_app(
        ThumbnailViewerSettings(
            roots=(tmp_path,), cache_dir=tmp_path / "cache", database=test_database
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def ids(client: httpx2.AsyncClient, session: AsyncSession) -> list[int]:
    """Return the ids of the five images, rated 1 to 5."""
    return list(await session.scalars(select(CatalogImage.id).order_by(CatalogImage.rating)))


async def _album(client: httpx2.AsyncClient, image_ids: list[int], name: str = "Urlaub") -> int:
    response = await client.post(URL, json={"name": name, "image_ids": image_ids})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _post(client: httpx2.AsyncClient, url: str, status: int = 200, **body: Any) -> Any:
    response = await client.post(url, json=body)
    assert response.status_code == status, response.text
    return response.json()


async def _order(client: httpx2.AsyncClient, album: int, **params: Any) -> list[int]:
    query = {"collection": album, "order": "album", "rejected": True, "missing": "show", **params}
    page = (await client.get("/api/catalog/images", params=query)).json()
    assert page["total"] == len(page["images"])
    return [image["id"] for image in page["images"]]


async def test_create_add_and_take_out(client: httpx2.AsyncClient, ids: list[int]) -> None:
    a, b, c, d, _ = ids
    album = await _album(client, [c, a, c])  # twice the same image counts once
    (listed,) = (await client.get(URL)).json()
    assert (listed["kind"], listed["images"], listed["name"]) == ("album", 2, "Urlaub")
    assert await _order(client, album) == [c, a]

    added = await _post(client, f"{URL}/{album}/images", image_ids=[d, a, 999_999, b])
    assert (added["added"], added["present"], added["collection"]["images"]) == (2, 1, 4)
    assert await _order(client, album) == [c, a, d, b]

    left = await _post(client, f"{URL}/{album}/images/remove", image_ids=[a, 999_999])
    assert left["images"] == 3
    await _post(client, f"{URL}/{album}/images", image_ids=[a])  # comes back at the end
    assert await _order(client, album) == [c, d, b, a]


async def test_move_and_sort(client: httpx2.AsyncClient, ids: list[int]) -> None:
    a, b, c, d, e = ids
    album = await _album(client, ids)
    move = f"{URL}/{album}/move"
    await _post(client, move, image_ids=[d], before_id=a)
    assert await _order(client, album) == [d, a, b, c, e]
    await _post(client, move, image_ids=[c, d])  # to the end, in the order they had
    assert await _order(client, album) == [a, b, e, d, c]
    await _post(client, move, image_ids=[a, d], before_id=e)
    assert await _order(client, album) == [b, a, d, e, c]

    for wrong in ({"before_id": b}, {"before_id": 999_999}):
        await _post(client, move, 422, image_ids=[b], **wrong)
    await _post(client, move, 422, image_ids=[999_999])

    sort = f"{URL}/{album}/sort"
    await _post(client, sort, by="name")
    by_name = await _order(client, album)
    assert by_name == await _order(client, album, order="name")
    await _post(client, sort, by="reverse")
    assert await _order(client, album) == by_name[::-1]
    await _post(client, sort, by="taken")
    assert await _order(client, album) == await _order(client, album, order="taken")
    await _post(client, sort, 422, by="colour")


async def test_filters_work_inside_an_album(client: httpx2.AsyncClient, ids: list[int]) -> None:
    a, b, c, d, e = ids
    album = await _album(client, [e, a, d, b])
    other = await _album(client, [a, c], "anderes")  # an image can be in several albums
    assert await _order(client, other) == [a, c]
    assert await _order(client, album, min_rating=4) == [e, d]

    # moving goes by a neighbour: right also while a filter hides images between them
    await _post(client, f"{URL}/{album}/move", image_ids=[d], before_id=e)
    assert await _order(client, album) == [d, e, a, b]

    query = {"collection_id": album, "rejected": True}
    found = await client.post("/api/catalog/images/ids", params={"order": "album"}, json=query)
    assert found.json()["ids"] == [d, e, a, b]
    page = await _post(client, "/api/catalog/images", filter=query, order="album", limit=2)
    assert ([i["id"] for i in page["images"]], page["total"]) == ([d, e], 4)
    # the order of an album needs an album
    for response in (
        await client.get("/api/catalog/images", params={"order": "album"}),
        await client.post("/api/catalog/images", json={"order": "album"}),
        await client.post("/api/catalog/images/ids", params={"order": "album"}, json={}),
    ):
        assert response.status_code == 422


async def test_series_are_not_stacked_in_an_album(
    client: httpx2.AsyncClient, session: AsyncSession, ids: list[int]
) -> None:
    a, b, c, *_ = ids
    await create_series(session, [a, b], name="s")
    album = await _album(client, [b, c, a])
    assert await _order(client, album, stack=True) == [b, c, a]


async def test_names_and_kinds(client: httpx2.AsyncClient, ids: list[int]) -> None:
    album = await _album(client, ids[:2])
    saved = (await client.post(URL, json={"name": "Filter", "filter": {"tags": ["X"]}})).json()
    assert (saved["kind"], saved["images"]) == ("filter", None)

    # an album is neither made over a collection nor replaced by one
    await _post(client, URL, 409, name="filter", image_ids=[])
    await _post(client, URL, 409, name="urlaub", filter={}, overwrite=True)
    for body in ({}, {"filter": {}, "image_ids": []}):
        await _post(client, URL, 422, name="x", **body)
    assert (await client.patch(f"{URL}/{album}", json={"filter": {}})).status_code == 422
    changed = await client.patch(f"{URL}/{album}", json={"name": "Reise", "slideshow": {"a": 1}})
    assert (changed.json()["name"], changed.json()["images"]) == ("Reise", 2)

    # the album actions do not work on a filter or nothing
    for action, body in (
        ("images", {"image_ids": ids}),
        ("images/remove", {"image_ids": ids}),
        ("move", {"image_ids": ids}),
        ("sort", {"by": "name"}),
    ):
        await _post(client, f"{URL}/{saved['id']}/{action}", 422, **body)
        await _post(client, f"{URL}/999999/{action}", 404, **body)
    assert await _order(client, saved["id"]) == []

    assert (await client.delete(f"{URL}/{album}")).status_code == 204
    assert (await client.get("/api/catalog/stats")).json()["images"] == 5  # the images stay


async def test_an_album_has_a_limit(
    client: httpx2.AsyncClient, ids: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(albums, "MAX_ALBUM", 3)
    album = await _album(client, ids[:2])
    await _post(client, f"{URL}/{album}/images", 422, image_ids=ids[2:])
    await _post(client, f"{URL}/{album}/images", image_ids=ids[:3])
    assert await _order(client, album) == ids[:3]


async def test_a_removed_image_comes_back_to_its_place(
    client: httpx2.AsyncClient, session: AsyncSession, ids: list[int]
) -> None:
    a, b, c, *_ = ids
    album = await _album(client, [c, b, a])
    gone = await _album(client, [b], "bald weg")
    await client.post(
        "/api/catalog/images/remove", params={"undo_group": "r1"}, json={"image_ids": [b]}
    )
    assert await _order(client, album) == [c, a]
    assert await _order(client, gone) == []  # an empty album stays
    await client.delete(f"{URL}/{gone}")

    result = (await client.post("/api/catalog/undo/group/r1")).json()
    assert result["restored"] == 1
    assert await _order(client, album) == [c, b, a]


async def test_undo_entries_of_older_versions_have_no_albums(
    client: httpx2.AsyncClient, session: AsyncSession, ids: list[int]
) -> None:
    album = await _album(client, ids[:2])
    await client.post(
        "/api/catalog/images/remove", params={"undo_group": "r1"}, json={"image_ids": ids[:1]}
    )
    await session.execute(text("UPDATE catalog_undo_items SET before = before - 'albums'"))
    result = (await client.post("/api/catalog/undo/group/r1")).json()
    assert result["restored"] == 1
    assert await _order(client, album) == ids[1:2]


async def test_a_pair_takes_over_the_places_of_its_jpeg(
    client: httpx2.AsyncClient, session: AsyncSession, ids: list[int]
) -> None:
    raw, jpeg, c, *_ = ids
    for image_id, name in ((raw, "IMG_1.ARW"), (jpeg, "IMG_1.JPG")):
        await session.execute(
            update(CatalogImage)
            .where(CatalogImage.id == image_id)
            .values(path=f"/pics/{name}", filename=name)
        )
    session.expire_all()
    only_jpeg = await _album(client, [jpeg, c], "nur das JPEG")
    both = await _album(client, [jpeg, c, raw], "beide")

    assert await join_pair(session, raw, jpeg) == (raw, jpeg)
    assert await _order(client, only_jpeg) == [raw, c]
    assert await _order(client, both) == [c, raw]  # the RAW entry had a place of its own


async def test_moved_files_stay_in_their_album(
    client: httpx2.AsyncClient, session: AsyncSession, ids: list[int]
) -> None:
    album = await _album(client, ids[::-1])
    await relocate(session, "/pics", "/woanders", force=True)
    session.expire_all()
    assert await _order(client, album) == ids[::-1]
