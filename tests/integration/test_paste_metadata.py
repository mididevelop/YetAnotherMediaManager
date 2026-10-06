"""Paste copied metadata (rating, reject, color labels, tags) onto other images."""

from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog


def _img(dt_id: int, rating: int, labels: tuple[int, ...] = ()) -> DtImage:
    path = Path(f"/pics/img{dt_id}.jpg")
    return DtImage(
        id=dt_id,
        film_id=1,
        filename=path.name,
        version=0,
        source_path=str(path),
        local_path=path,
        width=None,
        height=None,
        taken_at=datetime(2025, 1, dt_id),
        imported_at=None,
        changed_at=None,
        rating=rating,
        rejected=False,
        color_labels=labels,
    )


# img1: the target with own tag "Old" and red; img2, img3: further targets
DATA = DarktableData(
    [_img(1, 1, (0,)), _img(2, 2), _img(3, 4, (3,))],
    complete_hierarchy([DtTag(1, "Old"), DtTag(2, "Places|City")]),
    [ImageTag(1, 1), ImageTag(3, 2)],
)


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await load_catalog(session, DATA)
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


async def _ids(session: AsyncSession) -> dict[str, int]:
    return dict((await session.execute(select(CatalogImage.filename, CatalogImage.id))).all())


async def test_paste_appends_labels_and_tags(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    ids = await _ids(session)
    body = {
        "image_ids": [ids["img1.jpg"], ids["img2.jpg"]],
        "rating": 5,
        "color_labels": [2],
        "tags": ["Urlaub|2025", "Old"],
    }
    result = (await client.post("/api/catalog/images/paste", json=body)).json()
    one, two = result["images"][str(ids["img1.jpg"])], result["images"][str(ids["img2.jpg"])]
    assert (one["rating"], one["color_labels"], one["rejected"]) == (5, [0, 2], False)
    assert one["tags"] == ["Old", "Urlaub|2025"]
    assert (two["rating"], two["color_labels"], two["tags"]) == (5, [2], ["Old", "Urlaub|2025"])
    assert "Urlaub|2025" in {t["path"] for t in result["tags"]}  # created on the way


async def test_paste_replace_sets_exactly_the_copied_parts(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    ids = await _ids(session)
    body = {
        "image_ids": [ids["img1.jpg"], ids["img3.jpg"]],
        "color_labels": [4],
        "tags": ["places|city"],  # matched case-insensitively
        "replace": True,
    }
    result = (await client.post("/api/catalog/images/paste", json=body)).json()
    for name, rating in (("img1.jpg", 1), ("img3.jpg", 4)):
        image = result["images"][str(ids[name])]
        assert (image["rating"], image["color_labels"], image["tags"]) == (
            rating,  # not pasted: unchanged
            [4],
            ["Places|City"],
        )

    # replacing with nothing clears labels and tags; reject alone works too
    cleared = await client.post(
        "/api/catalog/images/paste",
        json={"image_ids": [ids["img1.jpg"]], "color_labels": [], "tags": [], "replace": True},
    )
    assert cleared.json()["images"][str(ids["img1.jpg"])]["tags"] == []
    rejected = await client.post(
        "/api/catalog/images/paste", json={"image_ids": [ids["img2.jpg"]], "rejected": True}
    )
    assert rejected.json()["images"][str(ids["img2.jpg"])]["rejected"] is True


async def test_paste_errors(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    ids = await _ids(session)
    empty = await client.post("/api/catalog/images/paste", json={"image_ids": [ids["img1.jpg"]]})
    assert empty.status_code == 422
    unknown = await client.post(
        "/api/catalog/images/paste", json={"image_ids": [999999], "rating": 1}
    )
    assert unknown.status_code == 422
    bad = await client.post(
        "/api/catalog/images/paste", json={"image_ids": [ids["img1.jpg"]], "color_labels": [9]}
    )
    assert bad.status_code == 422
