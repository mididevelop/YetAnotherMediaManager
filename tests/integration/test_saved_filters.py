"""Saved filters (collections): create, overwrite, rename, delete."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogCollection
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

BEACH = {"tags": ["Beach"], "minRating": 3, "order": "rating"}


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await session.execute(delete(CatalogCollection))
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


async def test_save_list_overwrite_rename_delete(client: httpx2.AsyncClient) -> None:
    url = "/api/catalog/collections"
    created = await client.post(url, json={"name": "  Strand   gut ", "filter": BEACH})
    assert created.status_code == 201
    beach = created.json()
    assert (beach["name"], beach["filter"]) == ("Strand gut", BEACH)
    await client.post(url, json={"name": "alle", "filter": {}})
    assert [c["name"] for c in (await client.get(url)).json()] == ["alle", "Strand gut"]

    # names are unique regardless of case; overwrite replaces the filter
    again = await client.post(url, json={"name": "strand GUT", "filter": {}})
    assert again.status_code == 409
    replaced = await client.post(
        url, json={"name": "strand GUT", "filter": {"tags": ["X"]}, "overwrite": True}
    )
    assert replaced.json()["id"] == beach["id"]
    assert replaced.json()["filter"] == {"tags": ["X"]}

    renamed = await client.patch(f"{url}/{beach['id']}", json={"name": "Meer"})
    assert renamed.json()["name"] == "Meer"
    assert (await client.patch(f"{url}/{beach['id']}", json={"name": "ALLE"})).status_code == 409
    assert (await client.patch(f"{url}/{beach['id']}", json={"name": " "})).status_code == 422
    updated = await client.patch(f"{url}/{beach['id']}", json={"filter": BEACH})
    assert updated.json()["filter"] == BEACH

    assert (await client.delete(f"{url}/{beach['id']}")).status_code == 204
    assert (await client.delete(f"{url}/{beach['id']}")).status_code == 404
    assert (await client.patch(f"{url}/{beach['id']}", json={"name": "x"})).status_code == 404
    assert [c["name"] for c in (await client.get(url)).json()] == ["alle"]
