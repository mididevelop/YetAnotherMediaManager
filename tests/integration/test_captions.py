"""Captioning catalog images via the API: fields kept or replaced, prompt hints, resuming.

The fake captioner names the dominant colour of an image (``Rot``, ``Blau``).
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeCaptioner, FakeEncoder
from yamm.apps.captioner.conversion import _examples, _image_vector, _ranker
from yamm.apps.captioner.jobs import CAPTIONS
from yamm.apps.captioner.model import Captioner
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings
from yamm.shared.jobs import Job, JobStatus

from .catalog_data import load_catalog
from .test_catalog import _img


@pytest.fixture
async def ids(session: AsyncSession, tmp_path: Path) -> dict[str, int]:
    """File name -> catalog id of red.jpg, blue.jpg and gone.jpg (no file)."""
    pics = tmp_path / "pics"
    pics.mkdir()
    Image.new("RGB", (64, 48), "red").save(pics / "red.jpg")
    Image.new("RGB", (64, 48), "blue").save(pics / "blue.jpg")
    images = []
    for dt_id, name in enumerate(["red.jpg", "blue.jpg", "gone.jpg"], start=1):
        img = _img(dt_id, str(pics))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": name,
            "local_path": pics / name,
        }))  # fmt: skip
    await load_catalog(session, DarktableData(images, [], []))
    found = dict((await session.execute(select(CatalogImage.filename, CatalogImage.id))).all())
    await session.execute(
        update(CatalogImage).where(CatalogImage.filename == "gone.jpg").values(missing=True)
    )
    prompt = Prompt(
        source_path=str(pics / "red.json"),
        folder=str(pics),
        key="red",
        format="canonical",
        content_hash="0" * 40,
        core="a red square",
        effective="a red square",
        effective_hash="1" * 40,
        raw={},
    )
    session.add(prompt)
    await session.flush()
    session.add(PromptImage(image_id=found["red.jpg"], prompt_id=prompt.id))
    await session.flush()
    return found


@pytest.fixture
def make_app(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> Callable[[Callable[[CaptionSettings], Captioner]], FastAPI]:
    def make(factory: Callable[[CaptionSettings], Captioner]) -> FastAPI:
        app = tv_api.create_app(
            ThumbnailViewerSettings(
                database=test_database,
                cache_dir=tmp_path / "cache",
                upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            ),
            captioner_factory=factory,
        )

        @asynccontextmanager
        async def same_session() -> AsyncIterator[AsyncSession]:
            yield session

        async def shared_session() -> AsyncIterator[AsyncSession]:
            yield session

        app.state.yamm.captions.session_factory = same_session
        app.dependency_overrides[tv_api.get_session] = shared_session
        return app

    return make


def _client(app: FastAPI) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://t")


async def _texts(session: AsyncSession) -> dict[str, tuple[str | None, str | None]]:
    rows = await session.execute(
        select(CatalogImage.filename, CatalogImage.title, CatalogImage.description)
    )
    return {name: (title, description) for name, title, description in rows}


async def _run(app: FastAPI, body: dict) -> dict:
    async with _client(app) as client:
        response = await client.post("/api/captions/jobs", json=body)
        assert response.status_code == 202, response.text
        await app.state.yamm.captions.jobs.wait_idle()
        job = (await client.get(f"/api/captions/jobs/{response.json()['id']}")).json()
    assert job["status"] == "done", job
    return job


async def test_captions_fill_empty_fields(session: AsyncSession, ids, make_app) -> None:
    captioner = FakeCaptioner()
    app = make_app(lambda _: captioner)
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == ids["blue.jpg"]).values(title="Mein Titel")
    )
    async with _client(app) as client:
        status = (await client.get("/api/captions/status")).json()
    assert status == {
        "available": True,
        "offered": True,
        "agent": False,
        "image_size": 448,
        "model": "Qwen/Qwen3-VL-2B-Instruct",
        "language": "de",
    }

    job = await _run(app, {"image_ids": [ids["red.jpg"], ids["blue.jpg"], ids["gone.jpg"]]})
    assert job["result"] == {"images": 3, "written": 2, "skipped": 1, "failed": 0}
    assert job["progress"]["total"] == 3 and "image_ids" not in job["progress"]
    assert await _texts(session) == {
        "red.jpg": ("Rot", "Ein rotes Bild."),
        # the title stays, the empty description is filled
        "blue.jpg": ("Mein Titel", "Ein blaues Bild."),
        "gone.jpg": (None, None),
    }
    # the linked prompt is the hint of the red image
    assert captioner.hints == ["a red square", None]

    # nothing left to fill: the model is not even loaded
    loads = 0

    def counting(_: CaptionSettings) -> Captioner:
        nonlocal loads
        loads += 1
        return captioner

    job = await _run(make_app(counting), {"image_ids": [ids["red.jpg"], ids["blue.jpg"]]})
    assert job["result"]["skipped"] == 2 and loads == 0


async def test_overwrite_only_the_chosen_fields(session: AsyncSession, ids, make_app) -> None:
    captioner = FakeCaptioner()
    await session.execute(update(CatalogImage).values(title="Alt", description="Alte Beschreibung"))
    body = {
        "image_ids": [ids["red.jpg"]],
        "fields": ["title"],
        "overwrite": True,
        "use_prompt": False,
    }
    job = await _run(make_app(lambda _: captioner), body)
    assert job["params"] == {
        "images": 1,
        "fields": ["title"],
        "overwrite": True,
        "use_prompt": False,
    }
    assert (await _texts(session))["red.jpg"] == ("Rot", "Alte Beschreibung")
    assert captioner.hints == [None]


async def test_unreadable_images_and_errors(session: AsyncSession, ids, make_app, tmp_path) -> None:
    (tmp_path / "pics" / "red.jpg").write_bytes(b"no image")
    app = make_app(lambda _: FakeCaptioner())
    job = await _run(app, {"image_ids": [ids["red.jpg"], ids["blue.jpg"]]})
    assert job["result"] == {"images": 2, "written": 1, "skipped": 0, "failed": 1}

    async with _client(app) as client:
        assert (await client.get("/api/captions/jobs/nope")).status_code == 404
        bad = await client.post("/api/captions/jobs", json={"image_ids": [1], "fields": ["notes"]})
        assert bad.status_code == 422
        jobs = (await client.get("/api/captions/jobs")).json()
        assert [j["id"] for j in jobs] == [job["id"]]
        done = await client.post(f"/api/captions/jobs/{job['id']}/cancel")
        assert done.status_code == 409


async def test_an_interrupted_run_continues_where_it_stopped(
    session: AsyncSession, ids, make_app
) -> None:
    captioner = FakeCaptioner()
    app = make_app(lambda _: captioner)
    state = app.state.yamm
    # as restored from the database: the red image was done before the restart
    job = Job(
        kind=CAPTIONS,
        params={"images": 2, "fields": ["title", "description"], "overwrite": True},
        status=JobStatus.RUNNING,
        progress={"image_ids": [ids["red.jpg"], ids["blue.jpg"]], "processed": 1, "written": 1},
    )
    work = state.captions.resumers()[CAPTIONS](job)
    assert work is not None
    result = await work()
    assert (result.images, result.written) == (2, 2)
    texts = await _texts(session)
    assert texts["red.jpg"] == (None, None) and texts["blue.jpg"][0] == "Blau"
    assert state.captions.resumers()[CAPTIONS](Job(kind=CAPTIONS, params={})) is None


async def _convert(app: FastAPI, body: dict) -> dict:
    async with _client(app) as client:
        response = await client.post("/api/captions/prompts", json=body)
        assert response.status_code == 202, response.text
        await app.state.yamm.captions.jobs.wait_idle()
        return (await client.get(f"/api/captions/prompts/{response.json()['id']}")).json()


async def test_prompt_conversions_are_saved_beside_the_image(
    session: AsyncSession, ids, make_app
) -> None:
    app = make_app(lambda _: FakeCaptioner())
    body = {"image_id": ids["red.jpg"], "targets": ["midjourney", "sdxl"]}
    job = await _convert(app, body)
    assert (job["status"], job["phase"], job["saved"]) == ("done", "done", ["midjourney", "sdxl"])

    async with _client(app) as client:
        found = (await client.get(f"/api/prompts/suggestions?image_id={ids['red.jpg']}")).json()
        assert {s["target"]: s["text"] for s in found} == {
            "midjourney": "A RED SQUARE",
            "sdxl": "a red square",  # keywords already: tidied without the model
        }
        assert {s["target"]: s["model"] for s in found} == {
            "midjourney": "fake/vlm",
            "sdxl": None,
        }
        assert {s["target"]: s["details"] for s in found} == {
            "midjourney": {
                "path": "model",
                "style": "keywords",
                "candidates": 1,
                "kept": 1.0,
                "missing": [],
            },
            "sdxl": {
                "path": "mechanical",
                "style": "keywords",
                "tokens": 4,
                "generator": {"cfg": 6.0, "steps": 30, "sampler": "DPM++ 2M Karras"},
            },
        }

        # converting again replaces the proposal instead of adding one
        await _convert(app, {"image_id": ids["red.jpg"], "targets": ["sdxl"]})
        again = (await client.get(f"/api/prompts/suggestions?image_id={ids['red.jpg']}")).json()
        assert len(again) == 2

        # the original prompt is untouched
        prompt = await session.scalar(select(Prompt.effective))
        assert prompt == "a red square"

        removed = await client.delete(f"/api/prompts/suggestions/{found[0]['id']}")
        assert removed.status_code == 204
        assert (
            await client.delete(f"/api/prompts/suggestions/{found[0]['id']}")
        ).status_code == 404
        left = (await client.get(f"/api/prompts/suggestions?image_id={ids['red.jpg']}")).json()
        assert len(left) == 1

        # the catalog tile learns which converted prompts exist (the ⇄ badge)
        red, blue = ids["red.jpg"], ids["blue.jpg"]
        tiles = (await client.get("/api/catalog/images/by-id", params={"ids": [red, blue]})).json()
        assert tiles[str(red)]["prompt_targets"] == [left[0]["target"]]
        assert tiles[str(blue)]["prompt_targets"] == []

        # the filter "with / without an alternative prompt"
        async def listed(**filter_in: object) -> set[int]:
            body = {"filter": {"missing": "show", **filter_in}}
            page = (await client.post("/api/catalog/images", json=body)).json()
            return {i["id"] for i in page["images"]}

        assert await listed(has_suggestion=True) == {red}
        assert red not in await listed(has_suggestion=False)
        assert blue in await listed(has_suggestion=False)
        assert {red, blue} <= await listed()
        query = (await client.get("/api/catalog/images", params={"has_suggestion": "true"})).json()
        assert [i["id"] for i in query["images"]] == [red]


async def test_the_model_sees_the_image_only_when_asked(ids, make_app) -> None:
    captioner = FakeCaptioner()
    app = make_app(lambda _: captioner)
    body = {"image_id": ids["red.jpg"], "targets": ["flux"]}
    assert (await _convert(app, body))["status"] == "done"
    state = app.state.yamm
    state.captions.settings = replace(state.captions.settings, convert_with_image=True)
    assert (await _convert(app, body))["status"] == "done"
    [(without, _), (with_image, sample)] = captioner.rewrites
    assert without is None and with_image is not None and not sample


async def test_candidates_are_judged_by_the_image_vector(session: AsyncSession, ids) -> None:
    encoder = FakeEncoder()
    red = ids["red.jpg"]
    session.add(
        ImageClipEmbedding(
            image_id=red, embedding=encoder.encode_text("red"), model_name=encoder.model_name
        )
    )
    await session.flush()
    # only a vector of the search's model counts
    assert await _image_vector(session, red, "another/model") is None
    assert await _image_vector(session, red, None) is None
    vector = await _image_vector(session, red, encoder.model_name)
    assert vector is not None

    async def encode(texts: Sequence[str]) -> list[list[float]]:
        return encoder.encode_texts(texts)

    # the ranker runs in the worker thread of the conversion
    rank = _ranker(encode, vector, asyncio.get_running_loop())
    assert await asyncio.to_thread(rank, ["blue", "red"]) == pytest.approx([0.0, 1.0])

    async def broken(texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError("no encoder")

    failing = _ranker(broken, vector, asyncio.get_running_loop())
    assert await asyncio.to_thread(failing, ["red"]) is None


async def test_style_examples_come_from_well_rated_neighbours(
    session: AsyncSession, ids, tmp_path: Path
) -> None:
    encoder = FakeEncoder()
    model = encoder.model_name
    # the red image's own prompt is "a red square" (hash 1…); blue and gone get one each
    for name, text, text_hash in [
        ("blue.jpg", "blue sky, (white clouds:1.2), {calm|stormy} sea", "2" * 40),
        ("gone.jpg", "green field, trees", "3" * 40),
    ]:
        prompt = Prompt(
            source_path=str(tmp_path / f"{name}.json"),
            folder=str(tmp_path),
            key=name,
            format="canonical",
            content_hash="0" * 40,
            core=text,
            effective=text,
            effective_hash=text_hash,
            raw={},
        )
        session.add(prompt)
        await session.flush()
        session.add(PromptImage(image_id=ids[name], prompt_id=prompt.id))
    for name, colour in [("red.jpg", "red"), ("blue.jpg", "blue"), ("gone.jpg", "green")]:
        session.add(
            ImageClipEmbedding(
                image_id=ids[name], embedding=encoder.encode_text(colour), model_name=model
            )
        )
    await session.execute(update(CatalogImage).values(rating=5))
    await session.flush()
    red = encoder.encode_text("red")

    async def examples(clip_model: str = model, count: int = 2) -> list[str]:
        return await _examples(
            session, ids["red.jpg"], "1" * 40, red, clip_model, count, lambda t: len(t.split())
        )

    # the own image and the missing one do not count; syntax off, longest alternative
    assert await examples() == ["blue sky, white clouds, stormy sea"]
    assert await examples(clip_model="another/model") == []
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == ids["blue.jpg"]).values(rating=3)
    )
    assert await examples() == []
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.id == ids["blue.jpg"])
        .values(rating=5, rejected=True)
    )
    assert await examples() == []


async def test_keyword_prompt_for_sdxl_loads_no_model(ids, make_app) -> None:
    loads = 0

    def counting(_: CaptionSettings) -> Captioner:
        nonlocal loads
        loads += 1
        return FakeCaptioner()

    job = await _convert(make_app(counting), {"image_id": ids["red.jpg"], "targets": ["sdxl"]})
    assert (job["status"], job["saved"], loads) == ("done", ["sdxl"], 0)


async def test_prompt_conversion_needs_a_prompt(ids, make_app) -> None:
    app = make_app(lambda _: FakeCaptioner())
    job = await _convert(app, {"image_id": ids["blue.jpg"], "targets": ["flux"]})
    assert job["status"] == "failed" and "no prompt" in job["error"] and job["saved"] == []


@pytest.mark.parametrize("kind", [CatalogKind.DIGITAL_ART, CatalogKind.PHOTO])
async def test_digital_art_and_photo_catalogs_have_no_model(
    ids, make_app, kind: CatalogKind
) -> None:
    app = make_app(lambda _: FakeCaptioner())
    state = app.state.yamm
    state.context.catalog = replace(state.catalog, kind=kind)
    image = ids["red.jpg"]
    async with _client(app) as client:
        status = (await client.get("/api/captions/status")).json()
        assert status["available"] is False and status["offered"] is False
        for url, body in [
            ("/api/captions/jobs", {"image_ids": [image]}),
            ("/api/captions/tags", {"image_ids": [image]}),
            ("/api/captions/topics", {}),
            ("/api/captions/prompts", {"image_id": image, "targets": ["sdxl"]}),
        ]:
            refused = await client.post(url, json=body)
            assert refused.status_code == 403, url
        assert state.captions.jobs.list() == []
        # the jobs before stay readable
        assert (await client.get("/api/captions/jobs")).json() == []


async def test_a_generated_catalog_has_the_model(ids, make_app) -> None:
    app = make_app(lambda _: FakeCaptioner())
    state = app.state.yamm
    state.context.catalog = replace(state.catalog, kind=CatalogKind.GENERATIVE)
    async with _client(app) as client:
        status = (await client.get("/api/captions/status")).json()
    assert status["available"] is True and status["offered"] is True
    job = await _run(app, {"image_ids": [ids["red.jpg"]]})
    assert job["result"]["written"] == 1
