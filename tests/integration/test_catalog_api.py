"""Catalog HTTP API against PostgreSQL, sharing the rolled-back test session."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogRemoved
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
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
    images = [_img(1, str(pics), rating=4), _img(2, str(pics), rating=1), _img(3, "/nowhere")]
    tags = complete_hierarchy([DtTag(1, "Beach"), DtTag(2, "colors|red")])
    links = [ImageTag(1, 1), ImageTag(1, 2), ImageTag(2, 1)]
    await load_catalog(session, DarktableData(images, tags, links))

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


async def test_search_tags_folders_stats(client: httpx2.AsyncClient) -> None:
    page = (await client.get("/api/catalog/images", params={"tags": ["beach", "colors"]})).json()
    assert page["total"] == 1
    (image,) = page["images"]
    assert (image["filename"], image["rating"], image["tags"]) == (
        "img1.jpg",
        4,
        ["Beach", "colors|red"],
    )

    any_page = (
        await client.get("/api/catalog/images", params={"tags": ["Beach"], "min_rating": 2})
    ).json()
    assert [i["filename"] for i in any_page["images"]] == ["img1.jpg"]

    tags = {t["path"]: t for t in (await client.get("/api/catalog/tags")).json()}
    assert (tags["colors"]["direct"], tags["colors"]["total"]) == (0, 1)
    folders = (await client.get("/api/catalog/folders")).json()
    assert sum(f["images"] for f in folders) == 3
    assert (await client.get("/api/catalog/stats")).json()["images"] == 3


async def test_next_pages_are_not_counted(client: httpx2.AsyncClient) -> None:
    first = (await client.get("/api/catalog/images", params={"limit": 2})).json()
    rest = (
        await client.get("/api/catalog/images", params={"limit": 2, "offset": 2, "count": False})
    ).json()
    assert (first["total"], len(first["images"])) == (3, 2)
    assert (rest["total"], len(rest["images"])) == (None, 1)


async def test_tags_and_or(client: httpx2.AsyncClient) -> None:
    async def names(**params: object) -> list[str]:
        page = (await client.get("/api/catalog/images", params=params)).json()
        return sorted(i["filename"] for i in page["images"])

    both = await names(tags=["beach", "colors"], match="all")
    either = await names(tags=["beach", "colors"], match="any")
    assert both == ["img1.jpg"]
    assert set(both) <= set(either)
    # without sub-tags, "colors" itself is on no image
    assert await names(tags=["colors"], children=False) == []


async def test_remove_all_missing_images(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    await session.execute(
        update(CatalogImage).where(CatalogImage.folder == "/nowhere").values(missing=True)
    )
    removed = (await client.post("/api/catalog/images/remove-missing")).json()
    assert removed == {"removed": 1}
    stats = (await client.get("/api/catalog/stats")).json()
    assert (stats["images"], stats["missing"]) == (2, 0)
    # a later Darktable import does not bring it back
    assert await session.scalar(select(CatalogRemoved.darktable_id)) == 3
    assert (await client.post("/api/catalog/images/remove-missing")).json() == {"removed": 0}


async def test_ids_of_all_filtered_images(client: httpx2.AsyncClient) -> None:
    page = (await client.get("/api/catalog/images", params={"limit": 500})).json()
    everything = (await client.get("/api/catalog/images/ids")).json()["ids"]
    assert everything == sorted(i["id"] for i in page["images"])
    beach = (await client.get("/api/catalog/images/ids", params={"tags": ["Beach"]})).json()
    filtered = (await client.get("/api/catalog/images", params={"tags": ["Beach"]})).json()
    assert beach["ids"] == sorted(i["id"] for i in filtered["images"])
    assert (await client.get("/api/catalog/images/ids", params={"match": "x"})).status_code == 422


@pytest.mark.parametrize("order", ["taken", "taken_desc", "rating", "size", "name"])
async def test_ids_in_the_order_of_the_grid(client: httpx2.AsyncClient, order: str) -> None:
    page = (await client.get("/api/catalog/images", params={"order": order})).json()
    shown = [i["id"] for i in page["images"]]
    by_query = await client.get("/api/catalog/images/ids", params={"order": order})
    by_body = await client.post(f"/api/catalog/images/ids?order={order}", json={})
    assert by_query.json()["ids"] == shown
    assert by_body.json()["ids"] == shown


async def test_thumbnail_and_file_by_id(client: httpx2.AsyncClient) -> None:
    page = (await client.get("/api/catalog/images", params={"order": "name"})).json()
    by_name = {i["filename"]: i["id"] for i in page["images"]}
    thumb = await client.get(f"/api/catalog/images/{by_name['img1.jpg']}/thumbnail")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
    assert thumb.headers["cache-control"] == "no-cache"
    again = await client.get(
        f"/api/catalog/images/{by_name['img1.jpg']}/thumbnail",
        headers={"If-None-Match": thumb.headers["etag"]},
    )
    assert again.status_code == 304
    assert (await client.get(f"/api/catalog/images/{by_name['img1.jpg']}/file")).status_code == 200
    missing = await client.get(f"/api/catalog/images/{by_name['img3.jpg']}/thumbnail")
    assert missing.status_code == 404


async def test_invalid_parameters(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/catalog/images", params={"match": "x"})).status_code == 422
    assert (await client.get("/api/catalog/images", params={"min_rating": 9})).status_code == 422
    assert (await client.get("/api/catalog/jobs/unknown")).status_code == 404


async def test_create_assign_remove_via_api(client: httpx2.AsyncClient) -> None:
    created = await client.post("/api/catalog/tags", json={"path": "Urlaub|2025"})
    assert created.status_code == 201
    tree = {t["path"]: t for t in created.json()}
    assert tree["Urlaub|2025"]["user_created"] and not tree["Beach"]["user_created"]

    page = (await client.get("/api/catalog/images", params={"order": "name"})).json()
    img1 = next(i["id"] for i in page["images"] if i["filename"] == "img1.jpg")
    result = (
        await client.post(
            "/api/catalog/tagging", json={"image_ids": [img1], "add": ["Urlaub|2025"]}
        )
    ).json()
    assert result["images"][str(img1)]["user_tags"] == ["Urlaub|2025"]

    tag_id = tree["Urlaub|2025"]["id"]
    result = (
        await client.post("/api/catalog/tagging", json={"image_ids": [img1], "remove": [tag_id]})
    ).json()
    assert result["images"][str(img1)]["user_tags"] == []

    # imported tags can be renamed too
    renamed = await client.patch(f"/api/catalog/tags/{tree['Beach']['id']}", json={"name": "x"})
    assert renamed.status_code == 200 and "x" in {t["path"] for t in renamed.json()}
    assert (await client.post("/api/catalog/tags", json={"path": "a||b"})).status_code == 422
    assert (
        await client.post("/api/catalog/tagging", json={"image_ids": [img1]})
    ).status_code == 422
    assert (await client.delete(f"/api/catalog/tags/{tree['Urlaub']['id']}")).status_code == 200

    # synonyms and merging
    created = {
        t["path"]: t
        for t in (await client.post("/api/catalog/tags", json={"path": "Veranda"})).json()
    }
    terrasse = created["x"]["id"]
    put = await client.put(f"/api/catalog/tags/{terrasse}/synonyms", json={"synonyms": ["porch"]})
    assert {t["path"]: t for t in put.json()}["x"]["synonyms"] == ["porch"]
    clash = await client.put(
        f"/api/catalog/tags/{terrasse}/synonyms", json={"synonyms": ["veranda"]}
    )
    assert clash.status_code == 422
    merged = await client.post(
        f"/api/catalog/tags/{created['Veranda']['id']}/merge", json={"into": terrasse}
    )
    after = {t["path"]: t for t in merged.json()}
    assert "Veranda" not in after and after["x"]["synonyms"] == ["porch", "Veranda"]
    missing = await client.post(f"/api/catalog/tags/{terrasse}/merge", json={"into": 999_999})
    assert missing.status_code == 404
