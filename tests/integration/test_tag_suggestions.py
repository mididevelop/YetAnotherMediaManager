"""Tag suggestions from SigLIP vectors: similar tagged images and tag names vs. content.

Vectors are set by hand: images 1-4 are "red" (near channel 0), 5-7 "blue" (near
channel 2), image 8 is not analysed. FakeEncoder maps the tag names ``red`` and ``blue``
onto channels 0 and 2, every other name onto channel 3 (matching nothing).
"""

import math
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.darktable_manager.models import DtTag, ImageTag
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search import tag_suggestions
from yamm.apps.semantic_search.encoder import ImageTextEncoder
from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM, ImageClipEmbedding
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img

DEFAULT = FakeEncoder().model_name
TAGS = [
    DtTag(1, "Farbe|Rot"),
    DtTag(2, "Farbe|Blau"),
    DtTag(3, "Urlaub"),
    DtTag(4, "Farbe"),
    DtTag(5, "red"),
    DtTag(6, "blue"),
    DtTag(7, "darktable|format|jpg"),
]
LINKS = [
    *(ImageTag(i, 1) for i in (2, 3, 4)),
    *(ImageTag(i, 2) for i in (5, 6)),
    ImageTag(2, 3),
    *(ImageTag(i, 4) for i in (3, 4)),
    *(ImageTag(i, 7) for i in (2, 3, 4, 5)),
]


def _vector(channel: int, wobble: int) -> list[float]:
    """Unit vector on ``channel`` with a little of channel ``10 + wobble``."""
    vec = [0.0] * CLIP_EMBEDDING_DIM
    vec[channel], vec[10 + wobble] = 1.0, 0.1
    norm = math.hypot(1.0, 0.1)
    return [v / norm for v in vec]


@pytest.fixture
async def ids(session: AsyncSession) -> dict[int, int]:
    """Darktable id -> catalog image id of the eight images (vectors stored)."""
    images = [_img(n, "/pics") for n in range(1, 9)]
    await load_catalog(session, DarktableData(images, TAGS, LINKS))
    found = {
        int(name.removeprefix("img").removesuffix(".jpg")): image_id
        for name, image_id in await session.execute(select(CatalogImage.filename, CatalogImage.id))
    }
    for n in range(1, 8):
        vector = _vector(0 if n <= 4 else 2, n)
        session.add(ImageClipEmbedding(image_id=found[n], embedding=vector, model_name=DEFAULT))
    await session.flush()
    return found


@pytest.fixture
def client_for(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> Callable[..., httpx2.AsyncClient]:
    def make(
        factory: Callable[[SearchSettings], ImageTextEncoder], kind: CatalogKind | None = None
    ) -> httpx2.AsyncClient:
        app = tv_api.create_app(
            ThumbnailViewerSettings(
                database=test_database,
                cache_dir=tmp_path / "cache",
                upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            ),
            encoder_factory=factory,
        )

        async def same_session() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[tv_api.get_session] = same_session
        if kind is not None:
            state = app.state.yamm
            state.context.catalog = replace(state.catalog, kind=kind)
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://t")

    return make


@pytest.fixture(autouse=True)
def small_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seven analysed images are enough to compare tag names with (z from 0.5 on)."""
    monkeypatch.setattr(tag_suggestions, "MIN_BASELINE", 3)
    monkeypatch.setattr(tag_suggestions, "MIN_Z", 0.5)


async def _suggest(client: httpx2.AsyncClient, *image_ids: int) -> dict:
    response = await client.post("/api/search/tag-suggestions", json={"image_ids": image_ids})
    assert response.status_code == 200, response.text
    return response.json()


def _paths(result: dict) -> list[str]:
    return [s["path"] for s in result["suggestions"]]


async def test_suggestions_from_similar_images_and_the_content(ids, client_for) -> None:
    async with client_for(FakeEncoder) as client:
        result = await _suggest(client, ids[1])
        # the red neighbours carry Farbe|Rot (Farbe is implied by it); Urlaub only once;
        # the tag name "red" matches the image; darktable|… never
        assert _paths(result) == ["Farbe|Rot", "red"]
        rot, red = result["suggestions"]
        assert rot["similar"] == pytest.approx(1.0, abs=0.01)
        assert rot["content"] is None
        assert red["similar"] is None and red["content"] > 0.5
        assert (result["images"], result["analysed"], result["content"]) == (1, 1, True)

        # tags an image has (or a sub-tag of) are not suggested again
        result = await _suggest(client, ids[2])
        assert "Farbe|Rot" not in _paths(result) and "Farbe" not in _paths(result)

        # blue images: their own colour
        assert _paths(await _suggest(client, ids[7]))[0] == "Farbe|Blau"

        # a selection: not analysed images count nothing, but their tags do
        result = await _suggest(client, ids[1], ids[8])
        assert (result["images"], result["analysed"]) == (2, 1)
        assert _paths(result) == ["Farbe|Rot", "red"]
        result = await _suggest(client, ids[8])
        assert (result["analysed"], result["suggestions"], result["content"]) == (0, [], False)

        bad = await client.post("/api/search/tag-suggestions", json={"image_ids": []})
        assert bad.status_code == 422


async def test_without_the_model_only_similar_images_count(ids, client_for) -> None:
    def broken(_: SearchSettings) -> ImageTextEncoder:
        raise OSError("no network")

    async with client_for(broken) as client:
        result = await _suggest(client, ids[1])
    assert _paths(result) == ["Farbe|Rot"]
    assert result["content"] is False


async def test_tag_names_are_encoded_once(ids, client_for) -> None:
    encoder = FakeEncoder()
    async with client_for(lambda _: encoder) as client:
        await _suggest(client, ids[1])
        first = encoder.texts_encoded
        await _suggest(client, ids[5])
    # leaf names: Rot, Blau, Urlaub, Farbe, red, blue (darktable|… is no candidate)
    assert first == 6
    assert encoder.texts_encoded == first


async def _per_image(client: httpx2.AsyncClient, *image_ids: int) -> dict:
    response = await client.post(
        "/api/search/tag-suggestions/per-image", json={"image_ids": image_ids}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_suggestions_per_image(ids, client_for) -> None:
    async with client_for(FakeEncoder) as client:
        result = await _per_image(client, ids[1], ids[2], ids[7], ids[8])
        per_image = {int(i): [s["path"] for s in found] for i, found in result["images"].items()}
        # each image like a single selection; the unanalysed image 8 is left out
        assert per_image == {
            ids[1]: ["Farbe|Rot", "red"],
            ids[2]: [p for p in per_image[ids[2]] if p not in ("Farbe|Rot", "Farbe")],
            ids[7]: per_image[ids[7]],
        }
        assert per_image[ids[7]][0] == "Farbe|Blau"
        assert "red" in per_image[ids[2]]
        assert result["content"] is True

        # the same as asking for one image alone
        alone = await _suggest(client, ids[7])
        assert per_image[ids[7]] == _paths(alone)

        too_many = await client.post(
            "/api/search/tag-suggestions/per-image", json={"image_ids": list(range(1, 202))}
        )
        assert too_many.status_code == 422


async def _link_prompt(session: AsyncSession, image_id: int, effective: str) -> None:
    prompt = Prompt(
        source_path=f"/pics/{image_id}.json",
        folder="/pics",
        key=str(image_id),
        format="tornado",
        content_hash=str(image_id),
        core=effective,
        negative="red, blue, holiday",  # the negative prompt is no hint
        effective=effective,
        effective_hash=str(image_id),
        raw={},
    )
    session.add(prompt)
    await session.flush()
    session.add(PromptImage(image_id=image_id, prompt_id=prompt.id))
    await session.flush()


async def test_suggestions_from_the_prompt(ids, client_for, session: AsyncSession) -> None:
    urlaub = await session.scalar(select(CatalogTag).where(CatalogTag.path == "Urlaub"))
    assert urlaub is not None
    urlaub.synonyms = ["summer holiday", "vacation"]  # a German tag, English prompts
    await _link_prompt(session, ids[8], "a car on a summer holidays trip, (blue sky:1.2)")
    await _link_prompt(session, ids[1], "on vacation, the summer of a holiday")

    async with client_for(FakeEncoder) as client:
        # image 8 is not analysed: the prompt alone suggests (stems, phrases, synonyms)
        result = await _suggest(client, ids[8])
        assert result["analysed"] == 0
        found = {s["path"]: s["prompt"] for s in result["suggestions"]}
        assert found == {"Urlaub": "summer holiday", "blue": "blue"}
        assert all(s["similar"] is None and s["content"] is None for s in result["suggestions"])

        # an image with the tag gets no suggestion for it; "summer … holiday" is no phrase
        result = await _suggest(client, ids[1])
        urlaub_hint = {s["path"]: s["prompt"] for s in result["suggestions"]}["Urlaub"]
        assert urlaub_hint == "vacation"
        assert "Urlaub" not in _paths(await _suggest(client, ids[2]))  # has the tag

        # a selection: in the prompts of both
        result = await _suggest(client, ids[1], ids[8])
        assert "Urlaub" in _paths(result)

        per_image = (await _per_image(client, ids[8], ids[1]))["images"]
        assert {s["path"] for s in per_image[str(ids[8])]} == {"Urlaub", "blue"}
        assert "Urlaub" in {s["path"] for s in per_image[str(ids[1])]}


async def test_suggestions_from_the_file_name(ids, client_for, session: AsyncSession) -> None:
    urlaub = await session.scalar(select(CatalogTag).where(CatalogTag.path == "Urlaub"))
    assert urlaub is not None
    urlaub.synonyms = ["vacation"]
    image = await session.get(CatalogImage, ids[8])
    assert image is not None
    image.filename = "BlueCar_on_vacation_042.jpg"
    await session.flush()

    async with client_for(FakeEncoder, CatalogKind.DIGITAL_ART) as client:
        # image 8 is not analysed: the file name alone suggests (synonyms, camel case)
        result = await _suggest(client, ids[8])
        found = {s["path"]: s["file"] for s in result["suggestions"]}
        assert found == {"Urlaub": "vacation", "blue": "blue"}

        per_image = (await _per_image(client, ids[8]))["images"]
        assert {s["path"]: s["file"] for s in per_image[str(ids[8])]} == found

    # a catalog type without names in its paths does not look at file names
    async with client_for(FakeEncoder, CatalogKind.PHOTO) as client:
        assert (await _suggest(client, ids[8]))["suggestions"] == []
