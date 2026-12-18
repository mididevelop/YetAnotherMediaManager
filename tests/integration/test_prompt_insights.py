"""Prompt insights: generator statistics and filters, phrases, how images fit their prompt."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.models import ImageClipEmbedding, PromptClipEmbedding
from yamm.apps.semantic_search.prompt_fit import encode_prompts
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img

MODEL = FakeEncoder().model_name


@pytest.fixture
async def ids(session: AsyncSession) -> dict[int, int]:
    """Darktable id -> catalog image id of eight images."""
    await load_catalog(session, DarktableData([_img(n, "/pics") for n in range(1, 9)], [], []))
    return {
        int(name.removeprefix("img").removesuffix(".jpg")): image_id
        for name, image_id in await session.execute(select(CatalogImage.filename, CatalogImage.id))
    }


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        ),
        encoder_factory=FakeEncoder,
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://t"
    ) as c:
        yield c


async def _prompt(session: AsyncSession, text: str, image_ids: list[int], **params: object) -> None:
    prompt = Prompt(
        source_path=f"/pics/{text}.json",
        folder="/pics",
        key=text,
        format="tornado",
        content_hash=text,
        core=text,
        effective=text,
        effective_hash=text,
        raw={},
        **params,
    )
    session.add(prompt)
    await session.flush()
    session.add_all(PromptImage(image_id=i, prompt_id=prompt.id) for i in image_ids)
    await session.flush()


async def _rate(session: AsyncSession, image_id: int, rating: int, rejected: bool = False) -> None:
    image = await session.get(CatalogImage, image_id)
    assert image is not None
    image.rating, image.rejected = rating, rejected
    await session.flush()


async def _filenames(client: httpx2.AsyncClient, **filter_: object) -> set[str]:
    body = {"filter": {"min_rating": 0, **filter_}, "limit": 100}
    page = (await client.post("/api/catalog/images", json=body)).json()
    return {i["filename"] for i in page["images"]}


async def test_generator_statistics_and_filters(ids, client, session: AsyncSession) -> None:
    await _prompt(
        session, "fox", [ids[1], ids[2]], model="sdxl", sampler="euler", steps=20, cfg_scale=7.0
    )
    await _prompt(session, "owl", [ids[3]], model="flux", sampler="euler", steps=30, cfg_scale=3.5)
    await _rate(session, ids[1], 5)
    await _rate(session, ids[2], 0, rejected=True)
    await _rate(session, ids[3], 2)

    stats = (await client.get("/api/prompts/generators")).json()
    assert stats["images"] == 3
    sdxl = next(s for s in stats["model"] if s["value"] == "sdxl")
    assert (sdxl["images"], sdxl["rated"], sdxl["mean_rating"], sdxl["good"], sdxl["rejected"]) == (
        2,
        1,
        5.0,
        1,
        1,
    )
    assert stats["sampler"] == [
        {"value": "euler", "images": 3, "rated": 2, "mean_rating": 3.5, "good": 1, "rejected": 1}
    ]
    assert [s["value"] for s in stats["steps"]] == [20.0, 30.0]

    assert await _filenames(client, prompt_model="sdxl", rejected=True) == {"img1.jpg", "img2.jpg"}
    assert await _filenames(client, prompt_sampler="euler", steps_from=25) == {"img3.jpg"}
    assert await _filenames(client, cfg_from=4, cfg_to=8, rejected=True) == {"img1.jpg", "img2.jpg"}
    assert await _filenames(client, prompt_model="none") == set()


async def test_phrases_need_good_and_rejected_images(ids, client, session) -> None:
    await _prompt(session, "fox", [ids[1]])
    await _rate(session, ids[1], 5)
    phrases = (await client.get("/api/prompts/phrases")).json()
    assert phrases["ready"] is False and phrases["good"] == 1 and phrases["rejected"] == 0
    assert phrases["favoured"] == [] and phrases["needed"] > 1


async def test_images_fitting_their_prompt_poorly(ids, client, session: AsyncSession) -> None:
    # six images of a red prompt, one of them blue; a seventh with a prompt, not analysed;
    # an eighth, red, alone with a green prompt (no peers: never listed)
    await _prompt(session, "red", [ids[n] for n in range(1, 7)])
    await _prompt(session, "(blue sky:1.2)", [ids[7]])
    await _prompt(session, "green", [ids[8]])
    for n in (*range(1, 7), 8):
        session.add(
            ImageClipEmbedding(
                image_id=ids[n], embedding=FakeEncoder._vec(2 if n == 6 else 0), model_name=MODEL
            )
        )
    await session.flush()

    async def load() -> FakeEncoder:
        return encoder

    encoder = FakeEncoder()
    assert await encode_prompts(session, load, MODEL) == 3
    assert await encode_prompts(session, load, MODEL) == 0  # stored, not encoded again
    stored = await session.scalars(select(PromptClipEmbedding.effective_hash))
    assert set(stored) == {"red", "(blue sky:1.2)", "green"}

    fit = (await client.get("/api/search/prompt-fit")).json()
    assert fit["images"] == 7 and fit["missing"] == 1
    assert [p["id"] for p in fit["poor"]] == [ids[6]] and fit["poor_total"] == 1
    assert fit["poor"][0]["group"] == 6

    # a rejected image is no longer listed
    await _rate(session, ids[6], 0, rejected=True)
    assert (await client.get("/api/search/prompt-fit")).json()["poor"] == []
