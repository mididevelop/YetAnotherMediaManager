"""Prompt insights: generator statistics and filters, phrases, how images fit their prompt."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search import coverage, coverage_report, variant_fit
from yamm.apps.semantic_search.coverage import encode_phrases
from yamm.apps.semantic_search.models import (
    ImageClipEmbedding,
    PromptClipEmbedding,
    PromptPhraseEmbedding,
    PromptVariantEmbedding,
)
from yamm.apps.semantic_search.prompt_fit import encode_prompts
from yamm.apps.semantic_search.variant_fit import encode_variant_texts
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


async def test_fit_of_images_with_variants(
    ids, client, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # five images of "{green|blue}": four green, one blue; three red ones without a prompt
    monkeypatch.setattr(variant_fit, "MIN_BASELINE", 3)
    text = "{green|blue}"
    await _prompt(session, text, [ids[n] for n in range(1, 6)])
    channel = {1: 1, 2: 1, 3: 1, 4: 1, 5: 2, 6: 0, 7: 0, 8: 0}
    for n, c in channel.items():
        session.add(
            ImageClipEmbedding(image_id=ids[n], embedding=FakeEncoder._vec(c), model_name=MODEL)
        )
    # the template's vector leans to green, as a long template leans to some alternatives
    session.add(
        PromptClipEmbedding(effective_hash=text, embedding=FakeEncoder._vec(1), model_name=MODEL)
    )
    await session.flush()

    async def load() -> FakeEncoder:
        return encoder

    encoder = FakeEncoder()
    # without the alternatives shown, the blue image fits its prompt poorly
    assert [p["id"] for p in (await client.get("/api/search/prompt-fit")).json()["poor"]] == [
        ids[5]
    ]
    assert await encode_variant_texts(session, load, MODEL) == 0  # alternatives not encoded
    await encode_phrases(session, load, MODEL)
    assert await encode_variant_texts(session, load, MODEL) == 2  # "green" and "blue"
    assert await encode_variant_texts(session, load, MODEL) == 0  # stored, not encoded again
    fit = (await client.get("/api/search/prompt-fit")).json()
    assert fit["poor"] == [] and fit["images"] == 5

    # a text no image shows any more is dropped
    link = await session.scalar(select(PromptImage).where(PromptImage.image_id == ids[5]))
    await session.delete(link)
    await session.flush()
    assert await encode_variant_texts(session, load, MODEL) == 0
    assert len(list(await session.scalars(select(PromptVariantEmbedding.text_hash)))) == 1


async def test_prompt_coverage(
    ids, client, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # five images of one prompt: four green, one blue; three red ones without a prompt
    monkeypatch.setattr(coverage, "MIN_BASELINE", 3)
    text = "{green|blue},blue,green,Canon,wide sky"
    await _prompt(session, text, [ids[n] for n in range(1, 6)])
    channel = {1: 1, 2: 1, 3: 1, 4: 1, 5: 2, 6: 0, 7: 0, 8: 0}
    for n, c in channel.items():
        session.add(
            ImageClipEmbedding(image_id=ids[n], embedding=FakeEncoder._vec(c), model_name=MODEL)
        )
    await session.flush()

    before = (await client.get(f"/api/search/prompt-coverage/{ids[5]}")).json()
    unknown = (await client.get("/api/search/prompt-variants", params={"hash": text})).json()
    assert unknown["analysed"] is False and len(unknown["images"]) == 5
    assert {tuple(i["chosen"]) for i in unknown["images"]} == {(None,)}
    assert before["analysed"] is False and before["group"] == 5
    assert {p["verdict"] for p in before["pieces"]} == {"neutral", "technical"}
    assert (await client.get(f"/api/search/prompt-coverage/{ids[6]}")).status_code == 404

    async def load() -> FakeEncoder:
        return FakeEncoder()

    assert await encode_phrases(session, load, MODEL) == 3  # the technical one is left out
    assert await encode_phrases(session, load, MODEL) == 0  # stored, not encoded again
    stored = set(await session.scalars(select(PromptPhraseEmbedding.phrase)))
    assert stored == {"green", "blue", "wide sky"}

    def verdicts(found: dict) -> list[tuple[str, str]]:
        return [(text[p["start"] : p["end"]], p["verdict"]) for p in found["pieces"]]

    blue = (await client.get(f"/api/search/prompt-coverage/{ids[5]}")).json()
    assert blue["analysed"] is True and blue["text"] == text
    assert verdicts(blue) == [
        ("green", "not_chosen"),
        ("blue", "chosen"),
        ("blue", "clear"),
        ("green", "weaker"),  # the other images of the prompt show it clearly more
        ("Canon", "technical"),
        ("wide sky", "neutral"),
    ]
    green = (await client.get(f"/api/search/prompt-coverage/{ids[1]}")).json()
    assert [v for _, v in verdicts(green)][:2] == ["chosen", "not_chosen"]

    # the variants of all images of the prompt text
    variants = (await client.get("/api/search/prompt-variants", params={"hash": text})).json()
    assert variants["groups"] == [["green", "blue"]] and variants["analysed"] is True
    shown = {i["id"]: i["chosen"] for i in variants["images"]}
    assert shown == {ids[n]: [1 if n == 5 else 0] for n in range(1, 6)}
    missing = await client.get("/api/search/prompt-variants", params={"hash": "nope"})
    assert missing.status_code == 404

    # a phrase no prompt uses any more is dropped
    prompt = await session.scalar(select(Prompt).where(Prompt.effective_hash == text))
    assert prompt is not None
    prompt.core = prompt.effective = "{green|blue}"
    await session.flush()
    assert await encode_phrases(session, load, MODEL) == 0
    stored = set(await session.scalars(select(PromptPhraseEmbedding.phrase)))
    assert stored == {"green", "blue"}


async def test_catalog_coverage(
    ids, client, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # green images of a green prompt, blue ones of a blue prompt, both "wide sky" (seen by
    # no image); two images of a variant prompt, one green (4 stars), one blue (rejected)
    monkeypatch.setattr(coverage_report, "MIN_TEXTS", 1)
    monkeypatch.setattr(coverage_report, "MIN_SIDE", 2)
    monkeypatch.setattr(coverage_report, "MIN_BASELINE", 3)
    await _prompt(session, "green, wide sky", [ids[1], ids[2], ids[3]])
    await _prompt(session, "blue, wide sky", [ids[4], ids[5], ids[6]])
    await _prompt(session, "{green|blue}", [ids[7], ids[8]])
    channel = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 1, 8: 2}
    for n, c in channel.items():
        session.add(
            ImageClipEmbedding(image_id=ids[n], embedding=FakeEncoder._vec(c), model_name=MODEL)
        )
    await _rate(session, ids[7], 4)
    await _rate(session, ids[8], 0, rejected=True)
    await session.flush()

    before = (await client.get("/api/search/prompt-coverage")).json()
    assert before["images"] == 8 and before["missing_phrases"] == 3 and before["judged"] == 0

    async def load() -> FakeEncoder:
        return FakeEncoder()

    await encode_phrases(session, load, MODEL)
    found = (await client.get("/api/search/prompt-coverage")).json()
    assert found["missing_phrases"] == 0 and found["judged"] == 3
    assert [e["phrase"] for e in found["weakest"]] == ["wide sky"]
    assert {e["phrase"] for e in found["strongest"]} == {"green", "blue"}
    green = next(e for e in found["strongest"] if e["phrase"] == "green")
    assert green["images"] == 3 and green["texts"] == 1 and green["effect"] > 1
    alternatives = {a["phrase"]: a for a in found["alternatives"]}
    assert alternatives["green"]["images"] == 1 and alternatives["green"]["mean_rating"] == 4
    assert alternatives["green"]["good"] == 1 and alternatives["blue"]["rejected"] == 1
    assert alternatives["blue"]["paths"] == [
        await session.scalar(select(CatalogImage.path).where(CatalogImage.id == ids[8]))
    ]
    assert found["unclear"] == 0


async def test_prompt_families(ids, client, session: AsyncSession) -> None:
    # two prompts of one template (three and one image), one alone, one without images
    await _prompt(session, "a red fox in the snow, soft light", [ids[1], ids[2], ids[3]])
    await _prompt(session, "a grey fox in the snow, soft light", [ids[4]])
    await _prompt(session, "macro photo of a beetle", [ids[5]])
    await _prompt(session, "a blue fox in the snow, soft light", [])
    await _rate(session, ids[1], 4)
    await _rate(session, ids[2], 2)
    await _rate(session, ids[3], 0, rejected=True)

    page = (await client.get("/api/prompts/families")).json()
    assert page["total"] == 1 and page["texts"] == 3 and page["offset"] == 0
    family = page["families"][0]
    assert family["images"] == 4
    reference, other = family["members"]
    assert reference["text"] == "a red fox in the snow, soft light" and reference["changes"] == []
    assert reference["images"] == 3 and reference["rated"] == 2 and reference["rejected"] == 1
    assert reference["mean_rating"] == 3 and len(reference["sample_image_ids"]) == 3
    assert other["changes"] == [{"before": "red", "after": "grey"}]
    assert (await client.get("/api/prompts/families", params={"offset": 1})).json()[
        "families"
    ] == []

    hashes = [reference["effective_hash"], other["effective_hash"]]
    files = (await client.post("/api/prompts/files", json={"hashes": hashes})).json()
    expected = await session.scalars(
        select(CatalogImage.path).where(CatalogImage.id.in_([ids[n] for n in range(1, 5)]))
    )
    assert files["paths"] == sorted(expected)
