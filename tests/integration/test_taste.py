# ruff: noqa: F401, F811  (fixtures imported from test_tag_suggestions)
"""Taste profile: liked (rating 4+) vs rejected images on SigLIP vectors, unrated scored.

Liked images lie near channel 0, rejected ones near channel 2; of the unrated images the
first ten look like the liked ones, the last ten like the rejected ones.
"""

import math

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.darktable_manager.models import DtTag
from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM, ImageClipEmbedding
from yamm.apps.semantic_search.taste import MIN_EXAMPLES, auc_score, build_profile, taste_report
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage

from .catalog_data import load_catalog
from .test_catalog import _img
from .test_tag_suggestions import client_for

DEFAULT = FakeEncoder().model_name


def _vector(channel: int, wobble: int) -> list[float]:
    vec = [0.0] * CLIP_EMBEDDING_DIM
    vec[channel], vec[10 + wobble % 40] = 1.0, 0.3
    norm = math.hypot(1.0, 0.3)
    return [v / norm for v in vec]


async def _catalog(session: AsyncSession, liked: int, rejected: int) -> dict[str, list[int]]:
    """Catalog ids of the ``liked``, ``rejected``, ``like``/``reject`` looking unrated images."""
    total = liked + rejected + 20
    await load_catalog(
        session,
        DarktableData([_img(n, "/pics") for n in range(1, total + 1)], [], []),
    )
    found = sorted((await session.execute(select(CatalogImage.id))).scalars())
    groups = {
        "liked": found[:liked],
        "rejected": found[liked : liked + rejected],
        "like": found[liked + rejected : liked + rejected + 10],
        "reject": found[liked + rejected + 10 :],
    }
    await session.execute(update(CatalogImage).values(rating=0, rejected=False))
    await session.execute(
        update(CatalogImage).where(CatalogImage.id.in_(groups["liked"])).values(rating=5)
    )
    await session.execute(
        update(CatalogImage).where(CatalogImage.id.in_(groups["rejected"])).values(rejected=True)
    )
    for kind, channel in (("liked", 0), ("like", 0), ("rejected", 2), ("reject", 2)):
        for n, image_id in enumerate(groups[kind]):
            session.add(
                ImageClipEmbedding(
                    image_id=image_id, embedding=_vector(channel, n), model_name=DEFAULT
                )
            )
    await session.flush()
    return groups


def test_the_profile_separates_two_clouds() -> None:
    rng = np.random.default_rng(1)
    x = np.vstack([rng.normal(0.0, 1.0, (60, 20)) + 0.8, rng.normal(0.0, 1.0, (60, 20)) - 0.8])
    y = np.array([1.0] * 60 + [0.0] * 60)
    order = rng.permutation(len(y))
    *_, accuracy, auc = build_profile(x[order], y[order])
    assert accuracy > 0.85 and auc > 0.9
    assert auc_score(np.array([0.9, 0.8, 0.1]), np.array([1.0, 1.0, 0.0])) == 1.0


async def test_unrated_images_are_scored(session: AsyncSession) -> None:
    groups = await _catalog(session, liked=40, rejected=40)
    report = await taste_report(session, DEFAULT)
    assert report.ready and (report.liked, report.rejected, report.unrated) == (40, 40, 20)
    assert report.accuracy == 1.0 and report.auc == 1.0
    assert {s.image_id for s in report.favorites or []} == set(groups["like"])
    assert {s.image_id for s in report.rejects or []} == set(groups["reject"])
    assert (report.favorites_total, report.rejects_total) == (10, 10)
    probabilities = [s.probability for s in report.rejects or []]
    assert probabilities == sorted(probabilities)  # the most certain first


async def test_too_few_examples_make_no_profile(session: AsyncSession, client_for) -> None:
    await _catalog(session, liked=MIN_EXAMPLES, rejected=MIN_EXAMPLES - 1)
    async with client_for(lambda _: FakeEncoder()) as client:
        response = await client.get("/api/search/taste")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ready"] is False and body["rejected"] == MIN_EXAMPLES - 1
    assert body["needed"] == MIN_EXAMPLES and body["rejects"] == []
