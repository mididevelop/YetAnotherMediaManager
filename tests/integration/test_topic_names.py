# ruff: noqa: F401, F811  (fixtures imported from test_captions)
"""Names the vision-language model suggests for topics, ranked by the search by content.

The fake captioner names every colour as a title; the fake encoder knows which one fits.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import numpy as np
import pytest
from fastapi import FastAPI
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeCaptioner, FakeEncoder
from yamm.apps.captioner.topics import contact_sheet, parse_titles, rank_titles, typical
from yamm.apps.semantic_search.models import ImageClipEmbedding, ImageCluster
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img


def test_titles_are_read_without_numbers_quotes_and_sentences() -> None:
    answer = (
        "1. **Hund im Gras**\n- „hund im Bach“\n\nHund im gras\n"
        "Alle Bilder zeigen Hunde, die draußen in der Natur unterwegs sind.\n"
        "Kirche\nBerg\nSee\nMeer"
    )
    assert parse_titles(answer) == ["Hund im Gras", "Hund im Bach", "Kirche", "Berg"]
    assert parse_titles("…\n") == []


def test_the_best_title_sets_the_topic_apart() -> None:
    centre, *others = np.eye(3)
    # "Natur" fits every topic, "Hund" only the first one
    vectors = [[0.6, 0.6, 0.6], [0.5, 0.0, 0.0], [0.0, 0.9, 0.0]]
    titles = ["Natur", "Hund", "Kirche"]
    assert rank_titles(titles, vectors, centre, others) == ["Hund", "Natur", "Kirche"]
    # a name another topic has already goes to the end
    ranked = rank_titles(titles, vectors, centre, others, {"hund"})
    assert ranked == ["Natur", "Kirche", "Hund"]
    # the only topic: the title closest to it
    assert rank_titles(titles, vectors, centre, []) == ["Natur", "Hund", "Kirche"]


def test_typical_images_are_spread_over_the_nearer_half() -> None:
    assert typical(list(range(4))) == [0, 1, 2, 3]
    assert typical(list(range(22))) == [0, 2, 4, 6, 8, 10]


def test_the_sheet_holds_up_to_three_images_a_row() -> None:
    images = [Image.new("RGB", (40, 20), "red")] * 4
    assert contact_sheet(images, 40).size == (120, 80)
    assert contact_sheet(images[:2], 40).size == (80, 40)


@pytest.fixture
async def ids(session: AsyncSession, tmp_path: Path) -> dict[str, int]:
    """Three red and three blue images with files and vectors: file name -> catalog id."""
    pics = tmp_path / "pics"
    pics.mkdir()
    images, names = [], [f"{c}{n}.jpg" for c in ("red", "blue") for n in (1, 2, 3)]
    for dt_id, name in enumerate(names, start=1):
        Image.new("RGB", (64, 48), name.rstrip(".jpg123")).save(pics / name)
        img = _img(dt_id, str(pics))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": name,
            "local_path": pics / name,
        }))  # fmt: skip
    await load_catalog(session, DarktableData(images, [], []))
    found = dict((await session.execute(select(CatalogImage.filename, CatalogImage.id))).all())
    encoder = FakeEncoder()
    for name, image_id in found.items():
        vector = encoder.encode_text(name.rstrip(".jpg123"))
        session.add(
            ImageClipEmbedding(image_id=image_id, embedding=vector, model_name=encoder.model_name)
        )
    await session.flush()
    return found


@pytest.fixture
def make_app(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> Callable[[FakeCaptioner], FastAPI]:
    def make(captioner: FakeCaptioner) -> FastAPI:
        app = tv_api.create_app(
            ThumbnailViewerSettings(
                database=test_database,
                cache_dir=tmp_path / "cache",
                upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            ),
            encoder_factory=FakeEncoder,
            captioner_factory=lambda _: captioner,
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


async def _suggest(app: FastAPI, client: httpx2.AsyncClient, body: dict) -> dict:
    response = await client.post("/api/captions/topics", json=body)
    assert response.status_code == 202, response.text
    await app.state.yamm.captions.jobs.wait_idle()
    job = (await client.get(f"/api/captions/jobs/{response.json()['id']}")).json()
    assert job["status"] == "done", job["error"]
    return job["result"]


async def test_suggested_names_wait_for_a_click(ids, make_app) -> None:
    captioner = FakeCaptioner()
    app = make_app(captioner)
    url = "/api/search/clusters"
    async with _client(app) as client:
        first, second = (await client.post(url, json={"count": 2})).json()["clusters"]
        assert {first["name"], second["name"]} == {"Thema 1", "Thema 2"}
        assert first["suggestions"] == []

        result = await _suggest(app, client, {})
        assert (result["images"], result["written"]) == (2, 2)
        assert captioner.sheets == [(480, 160)] * 2
        topics = (await client.get(url)).json()["clusters"]
        assert {t["suggestions"][0] for t in topics} == {"Red", "Blue"}
        assert all(not t["renamed"] and t["name"].startswith("Thema ") for t in topics)
        # a photo catalog has no model: no suggestions shown, none adopted
        state = app.state.yamm
        kind = state.catalog.kind
        state.context.catalog = replace(state.catalog, kind=CatalogKind.PHOTO)
        assert all(t["suggestions"] == [] for t in (await client.get(url)).json()["clusters"])
        assert (await client.post(f"{url}/adopt-suggestions")).status_code == 403
        state.context.catalog = replace(state.catalog, kind=kind)
        # the job is listed for the topics, not among the captioning runs
        assert len((await client.get("/api/captions/topics")).json()) == 1
        assert (await client.get("/api/captions/jobs")).json() == []
        # every topic has suggestions now
        assert (await client.post("/api/captions/topics", json={})).status_code == 409

        # discard those of one topic, name it by hand, adopt the rest
        one, other = topics
        assert (await client.delete(f"{url}/{one['id']}/suggestions")).status_code == 204
        assert (await client.delete(f"{url}/999999/suggestions")).status_code == 404
        adopted = (await client.post(f"{url}/adopt-suggestions")).json()["clusters"]
        by_id = {t["id"]: t for t in adopted}
        assert by_id[one["id"]]["name"] == one["name"] and not by_id[one["id"]]["renamed"]
        assert by_id[other["id"]]["name"] == other["suggestions"][0]
        assert by_id[other["id"]]["renamed"] and by_id[other["id"]]["suggestions"] == []

        # asked for one topic: a name by hand clears its suggestions
        await _suggest(app, client, {"cluster_ids": [one["id"]]})
        named = await client.patch(f"{url}/{one['id']}", json={"name": "Meins"})
        assert named.json()["suggestions"] == [] and named.json()["name"] == "Meins"


async def test_topics_gone_or_without_files_are_skipped(
    session: AsyncSession, ids, make_app
) -> None:
    app = make_app(FakeCaptioner())
    async with _client(app) as client:
        topics = (await client.post("/api/search/clusters", json={"count": 2})).json()["clusters"]
        for image in await session.scalars(
            select(CatalogImage).where(CatalogImage.filename.startswith("red"))
        ):
            image.missing = True
        await session.flush()
        result = await _suggest(app, client, {"cluster_ids": [999_999, *(t["id"] for t in topics)]})
        assert (result["written"], result["skipped"], result["failed"]) == (1, 2, 0)
