"""Similar catalog images from stored embeddings, path filter and the links between apps."""

import math
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.links import AppLink

from .catalog_data import clear_catalog

MODEL = "resnet50"


def _vector(angle: float) -> list[float]:
    """Unit vector in the plane of the first two axes: cosine distance = 1 - cos(angle)."""
    v = [0.0] * EMBEDDING_DIM
    v[0], v[1] = math.cos(angle), math.sin(angle)
    return v


async def _add(session: AsyncSession, name: str, angle: float | None, **extra: object) -> int:
    path = f"/media/gen/{name}"
    image_id = await session.scalar(
        insert(CatalogImage)
        .values(path=path, source_path=path, folder="/media/gen", filename=name, **extra)
        .returning(CatalogImage.id)
    )
    if angle is not None:
        await session.execute(
            insert(ImageEmbedding).values(
                file_path=path, embedding=_vector(angle), model_name=MODEL
            )
        )
    assert image_id is not None
    return image_id


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    await session.execute(delete(ImageEmbedding))
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            duplicate_viewer=AppLink(port=9002),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


async def test_similar_images_nearest_first_within_the_distance(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    source = await _add(session, "source.jpg", 0.0)
    await _add(session, "near.jpg", 0.1)  # distance ≈ 0.005
    await _add(session, "closer.jpg", 0.05)  # ≈ 0.00125
    await _add(session, "far.jpg", 1.5)  # ≈ 0.93
    await _add(session, "gone.jpg", 0.02, missing=True)
    await _add(session, "unscanned.jpg", None)
    # an embedding of another extractor is not comparable
    other = "/media/gen/other.jpg"
    await session.execute(
        insert(CatalogImage).values(
            path=other, source_path=other, folder="/media/gen", filename="other.jpg"
        )
    )
    await session.execute(
        insert(ImageEmbedding).values(file_path=other, embedding=_vector(0.0), model_name="x")
    )

    page = (await client.get(f"/api/catalog/images/{source}/similar")).json()
    assert page["indexed"] is True
    assert page["source"]["filename"] == "source.jpg"
    assert [i["filename"] for i in page["images"]] == ["closer.jpg", "near.jpg"]
    assert page["images"][0]["distance"] == pytest.approx(1 - math.cos(0.05), abs=1e-4)

    wide = (await client.get(f"/api/catalog/images/{source}/similar?max_distance=1")).json()
    assert [i["filename"] for i in wide["images"]] == ["closer.jpg", "near.jpg", "far.jpg"]
    one = (await client.get(f"/api/catalog/images/{source}/similar?limit=1")).json()
    assert [i["filename"] for i in one["images"]] == ["closer.jpg"]


async def test_similar_images_of_an_unscanned_or_unknown_image(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    unscanned = await _add(session, "unscanned.jpg", None)
    await _add(session, "near.jpg", 0.1)
    page = (await client.get(f"/api/catalog/images/{unscanned}/similar")).json()
    assert (page["indexed"], page["images"]) == (False, [])
    assert (await client.get("/api/catalog/images/999999/similar")).status_code == 404


async def test_filter_by_paths_and_links(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        await _add(session, name, None)
    page = (
        await client.get(
            "/api/catalog/images", params={"paths": ["/media/gen/a.jpg", "/media/gen/c.jpg"]}
        )
    ).json()
    assert sorted(i["filename"] for i in page["images"]) == ["a.jpg", "c.jpg"]
    assert (await client.get("/api/links")).json() == {
        "duplicate_viewer": {"port": 9002, "url": None}
    }
