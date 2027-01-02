"""Semantic search analysis against PostgreSQL: storing, outdated vectors, cascade, jobs, CLI.

Runs inside the rolled-back test session (the CLI test uses its own database).
"""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from PIL import Image
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.db import recreate_database, run_async, with_database
from tests.fakes import FakeCNN, FakeEncoder
from yamm.apps.duplicate_finder import cli
from yamm.apps.duplicate_finder.api import ThumbnailInput
from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.semantic_search.analysis import CLIP_ANALYSIS, thumbnail_source
from yamm.apps.semantic_search.encoder import ImageTextEncoder
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.semantic_search.service import catalog_files, encode_outdated
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings, create_engine

from .catalog_data import load_catalog
from .test_catalog import _img

DB = "yamm_test"
#: model name of :class:`FakeEncoder` (SigLIP 2 base)
DEFAULT = FakeEncoder().model_name


def _images(pics: Path) -> DarktableData:
    """red.jpg twice (Darktable versions 0 and 1), blue.jpg, gone.jpg (no file)."""
    images = []
    for dt_id, (name, version) in enumerate(
        [("red.jpg", 0), ("red.jpg", 1), ("blue.jpg", 0), ("gone.jpg", 0)], start=1
    ):
        img = _img(dt_id, str(pics), version=version)
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": name,
            "local_path": pics / name,
        }))  # fmt: skip
    return DarktableData(images, [], [])


@pytest.fixture
async def pics(session: AsyncSession, tmp_path: Path) -> Path:
    pics = tmp_path / "pics"
    pics.mkdir()
    Image.new("RGB", (64, 48), "red").save(pics / "red.jpg")
    Image.new("RGB", (64, 48), "blue").save(pics / "blue.jpg")
    await load_catalog(session, _images(pics))
    return pics


async def _stored(session: AsyncSession) -> dict[str, list[int]]:
    """Catalog image file name -> index of the stored unit vector, per catalog image."""
    rows = await session.execute(
        select(CatalogImage.filename, ImageClipEmbedding.embedding)
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .order_by(CatalogImage.id)
    )
    found: dict[str, list[int]] = {}
    for name, vector in rows:
        found.setdefault(name, []).append(list(vector).index(1.0))
    return found


async def test_one_vector_per_file_stored_for_every_catalog_image(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    encoder = FakeEncoder()
    loads = 0

    async def load() -> ImageTextEncoder:
        nonlocal loads
        loads += 1
        return encoder

    files = await catalog_files(session)
    assert sorted(f.path.name for f in files) == ["blue.jpg", "gone.jpg", "red.jpg"]
    progress = ScanProgress()
    source = thumbnail_source(ThumbnailInput(tmp_path / "cache", DB))
    assert (
        await encode_outdated(session, load, files, DEFAULT, source=source, progress=progress) == 2
    )
    assert (progress.total, progress.reused) == (2, 0)  # gone.jpg: no file, left out
    assert encoder.encoded == 2  # red.jpg once for both versions
    assert await _stored(session) == {"red.jpg": [0, 0], "blue.jpg": [2]}
    assert len(list((tmp_path / "cache").rglob("*_256.webp"))) == 2  # read the thumbnails

    # nothing outdated: the model is not even loaded
    assert await encode_outdated(session, load, files, DEFAULT, source=source) == 0
    assert loads == 1

    # a changed file is encoded again, as is everything for another model
    stamp = (pics / "blue.jpg").stat().st_mtime + 3600
    os.utime(pics / "blue.jpg", (stamp, stamp))
    assert await encode_outdated(session, load, files, DEFAULT) == 1
    other = FakeEncoder(SearchSettings(model="other/model"))

    async def load_other() -> ImageTextEncoder:
        return other

    assert await encode_outdated(session, load_other, files, "other/model") == 2
    models = await session.scalars(select(func.distinct(ImageClipEmbedding.model_name)))
    assert list(models) == ["other/model"]
    with pytest.raises(ValueError, match="expected"):
        await encode_outdated(session, load, files, "third/model")


async def test_embeddings_go_with_their_catalog_image(session: AsyncSession, pics: Path) -> None:
    files = await catalog_files(session)
    encoder = FakeEncoder()

    async def load() -> ImageTextEncoder:
        return encoder

    await encode_outdated(session, load, files, DEFAULT)
    await session.execute(delete(CatalogImage).where(CatalogImage.filename == "red.jpg"))
    assert await _stored(session) == {"blue.jpg": [2]}


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


async def test_maintenance_queues_the_clip_analysis_on_the_duplicate_queue(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            search=SearchSettings(auto_analyse=True),
        ),
        cnn_factory=FakeCNN,  # type: ignore[arg-type]
        encoder_factory=FakeEncoder,
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    state = app.state.yamm
    state.session_factory = _factory(session)
    state.search.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        started = await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        assert started.status_code == 202, started.text
        await state.jobs.wait_idle()
        await state.duplicates.jobs.wait_idle()
        (job,) = [j for j in state.duplicates.jobs.list() if j.kind == CLIP_ANALYSIS]
        assert job.status == "done", job.error
        assert job.snapshot()[1] == {"images": 2, "reused": 0, "encoded": 2, "unreadable": 0}
        # the duplicate finder's job list shows only its own jobs
        kinds = {j["kind"] for j in (await client.get("/api/duplicates/jobs")).json()}
        assert CLIP_ANALYSIS not in kinds
    assert await _stored(session) == {"red.jpg": [0, 0], "blue.jpg": [2]}


ANALYSE_DB = "yamm_clip_analyse_test"


async def _fill(db: DatabaseSettings, pics: Path) -> None:
    engine = create_engine(db)
    try:
        async with AsyncSession(engine) as session:
            await load_catalog(session, _images(pics))
            await session.commit()
    finally:
        await engine.dispose()


async def _count(db: DatabaseSettings) -> int:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(select(func.count()).select_from(ImageClipEmbedding)) or 0
    finally:
        await engine.dispose()


def test_analyse_command_clip_only(
    test_database: DatabaseSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    db = run_async(recreate_database(with_database(test_database.url, ANALYSE_DB)))
    pics = tmp_path / "pics"
    pics.mkdir()
    for name in ("red.jpg", "blue.jpg"):
        Image.new("RGB", (8, 8), name.removesuffix(".jpg")).save(pics / name)
    run_async(_fill(db, pics))
    conf = tmp_path / "yamm.conf"
    conf.write_text(f"CacheDir {tmp_path / 'cache'}\n<Database>\n    Url {db.url}\n</Database>\n")
    monkeypatch.setattr(cli, "default_encoder_factory", FakeEncoder)
    monkeypatch.setattr(cli, "clip_installed", lambda: True)
    monkeypatch.setattr(cli, "ml_installed", lambda: False)  # not needed for --clip-only

    cli.main(["-c", str(conf), "--clip-only"])
    out = capsys.readouterr().out
    assert "Inhaltssuche, 2 Bilddateien: 2 neu analysiert, 0 waren schon analysiert" in out
    assert "ResNet-50" not in out
    assert run_async(_count(db)) == 3  # red.jpg's two versions share one vector

    monkeypatch.setattr(cli, "clip_installed", lambda: False)
    with pytest.raises(SystemExit, match="uv sync --extra clip"):
        cli.main(["-c", str(conf), "--clip-only"])


async def test_search_by_content_ranks_the_filtered_images(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    def broken(_: SearchSettings) -> ImageTextEncoder:
        raise OSError("no network")

    def app_with(encoder_factory: Callable[[SearchSettings], ImageTextEncoder]) -> FastAPI:
        app = tv_api.create_app(
            ThumbnailViewerSettings(
                database=test_database,
                cache_dir=tmp_path / "cache",
                upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            ),
            encoder_factory=encoder_factory,
        )

        async def same_session() -> AsyncIterator[AsyncSession]:
            yield session

        app.dependency_overrides[tv_api.get_session] = same_session
        return app

    encoder = FakeEncoder()

    async def load() -> ImageTextEncoder:
        return encoder

    await encode_outdated(session, load, await catalog_files(session), DEFAULT)
    transport = httpx2.ASGITransport(app=app_with(FakeEncoder))
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/api/catalog/stats")).json()["semantic_search"] is True
        found = await client.get("/api/catalog/images/semantic", params={"q": " blue "})
        assert found.status_code == 200, found.text
        page = found.json()
        assert page["query"] == "blue"
        assert page["analysed"] == page["total"] == 3  # gone.jpg has no file
        assert [i["filename"] for i in page["images"]] == ["blue.jpg", "red.jpg", "red.jpg"]
        # pages go on where the last one ended
        params = {"q": "blue", "limit": 2, "offset": 1}
        page = (await client.get("/api/catalog/images/semantic", params=params)).json()
        assert [i["filename"] for i in page["images"]] == ["red.jpg", "red.jpg"]
        assert (page["offset"], page["total"]) == (1, 3)
        # the catalog filter restricts the images, the limit cuts the ranking
        params = {"q": "red", "filename": "red", "limit": 1}
        page = (await client.get("/api/catalog/images/semantic", params=params)).json()
        assert [i["filename"] for i in page["images"]] == ["red.jpg"]
        unknown = {"q": "red", "tags": "no|such|tag"}
        assert (await client.get("/api/catalog/images/semantic", params=unknown)).json()[
            "images"
        ] == []
        blank = await client.get("/api/catalog/images/semantic", params={"q": "  "})
        assert blank.status_code == 422
        both = await client.get("/api/catalog/images/semantic", params={"q": "red", "like": 1})
        assert both.status_code == 422

        # an image as the query needs no model: its stored vector is compared
        ids = dict(
            (await session.execute(select(CatalogImage.filename, func.min(CatalogImage.id))
             .group_by(CatalogImage.filename))).all()
        )  # fmt: skip
        found = await client.get("/api/catalog/images/semantic", params={"like": ids["blue.jpg"]})
        assert found.status_code == 200, found.text
        page = found.json()
        assert (page["source"]["filename"], page["indexed"], page["query"]) == (
            "blue.jpg",
            True,
            "",
        )
        assert [i["filename"] for i in page["images"]] == ["red.jpg", "red.jpg"]
        assert page["total"] == 2  # the source's file is left out
        # red.jpg's other version shares the file: it is left out too
        page = (
            await client.get("/api/catalog/images/semantic", params={"like": ids["red.jpg"]})
        ).json()
        assert [i["filename"] for i in page["images"]] == ["blue.jpg"]
        # not analysed: nothing to compare
        page = (
            await client.get("/api/catalog/images/semantic", params={"like": ids["gone.jpg"]})
        ).json()
        assert (page["indexed"], page["images"], page["total"]) == (False, [], 0)
        unknown_image = await client.get("/api/catalog/images/semantic", params={"like": 999999})
        assert unknown_image.status_code == 404


async def test_analysis_started_and_followed_through_the_search_api(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        ),
        cnn_factory=FakeCNN,  # type: ignore[arg-type]
        encoder_factory=FakeEncoder,
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    state = app.state.yamm
    state.search.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        stats = (await client.get("/api/search/stats")).json()
        assert stats == {"analysed": 0, "unanalysed": 4, "available": True, "model": DEFAULT}
        started = await client.post("/api/search/analyse")
        assert started.status_code == 202, started.text
        job = started.json()
        assert job["kind"] == CLIP_ANALYSIS
        await state.duplicates.jobs.wait_idle()

        done = (await client.get(f"/api/search/jobs/{job['id']}")).json()
        assert done["status"] == "done", done["error"]
        assert done["result"] == {"images": 2, "reused": 0, "encoded": 2, "unreadable": 0}
        assert [j["id"] for j in (await client.get("/api/search/jobs")).json()] == [job["id"]]
        cancel = await client.post(f"/api/search/jobs/{job['id']}/cancel")
        assert cancel.status_code == 409
        # gone.jpg is not flagged missing yet: it stays to be analysed
        stats = (await client.get("/api/search/stats")).json()
        assert (stats["analysed"], stats["unanalysed"]) == (3, 1)

        # the duplicate finder's jobs share the queue, but not this API
        scan = await client.post("/api/duplicates/analyse")
        await state.duplicates.jobs.wait_idle()
        assert (await client.get(f"/api/search/jobs/{scan.json()['id']}")).status_code == 404
        assert (await client.get("/api/search/jobs/nope")).status_code == 404
