# ruff: noqa: F401, F811  (fixtures imported from test_tag_suggestions)
"""Series outliers: the image that looks unlike the rest of its series is named."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.semantic_search.outliers import MIN_IMAGES, series_outliers
from yamm.apps.thumbnail_viewer.series import create_series

from .test_tag_suggestions import DEFAULT, _vector, client_for, ids


async def _series(session: AsyncSession, ids: dict[int, int], members: list[int]) -> int:
    series = await create_series(session, [ids[n] for n in members], name="Test")
    await session.flush()
    return series.id


async def test_the_odd_image_out_is_named(session: AsyncSession, ids) -> None:
    # images 1-4 are red (channel 0), 5-7 blue (channel 2): the blue one stands out
    series_id = await _series(session, ids, [1, 2, 3, 4, 5])
    found = await series_outliers(session, series_id, DEFAULT)
    assert (found.analysed, found.images) == (5, 5)
    assert [o.image_id for o in found.outliers] == [ids[5]]


async def test_a_uniform_series_has_no_outliers(session: AsyncSession, ids) -> None:
    series_id = await _series(session, ids, [1, 2, 3, 4])
    assert (await series_outliers(session, series_id, DEFAULT)).outliers == []


async def test_small_or_unanalysed_series_are_not_judged(session: AsyncSession, ids) -> None:
    # image 8 has no vector: 3 analysed images are too few
    series_id = await _series(session, ids, [1, 2, 5, 8])
    found = await series_outliers(session, series_id, DEFAULT)
    assert (found.analysed, found.images, found.outliers) == (3, 4, [])
    assert found.analysed < MIN_IMAGES


async def test_the_endpoint(session: AsyncSession, ids, client_for) -> None:
    series_id = await _series(session, ids, [1, 2, 3, 4, 5])
    async with client_for(lambda _: FakeEncoder()) as client:
        response = await client.get(f"/api/search/series/{series_id}/outliers")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [o["id"] for o in body["outliers"]] == [ids[5]] and body["analysed"] == 5
