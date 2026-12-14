"""Missing files, maintenance job (file check + thumbnails) and catalog duplicate scans.

Everything runs inside the rolled-back test session: jobs get a session factory that
hands out that very session.
"""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import ClassVar

import httpx2
import pytest
from fastapi import FastAPI
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeCNN
from tests.shared.test_thumbnails import truncated_jpeg, turned_jpeg
from yamm.apps.darktable_manager.models import DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.duplicate_finder.variants import (
    VariantError,
    mark_variants,
    unmark_variants,
    variant_groups_of_images,
)
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    MissingMode,
    catalog_stats,
    folder_counts,
    image_paths,
    mark_missing,
    search_images,
)
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.models import DAMAGE_TRUNCATED, DAMAGE_UNREADABLE, CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.thumbnail_cache import thumbnail_path
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.thumbnails import file_thumbnail_path, lens_marker, upright_marker

from .catalog_data import load_catalog
from .test_catalog import _img

pytest.importorskip("numpy")

#: the test catalog's database: names its folder in the thumbnail cache
DB = "yamm_test"


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def pics(session: AsyncSession, tmp_path: Path) -> Path:
    """Catalog: a1/a2 look alike (FakeCNN: same first letter), b1 differs, c1 is gone."""
    pics = tmp_path / "pics"
    (pics / "sub").mkdir(parents=True)
    Image.new("RGB", (64, 48), "red").save(pics / "a1.jpg")
    Image.new("RGB", (32, 24), "red").save(pics / "sub" / "a2.jpg")
    Image.new("RGB", (64, 48), "blue").save(pics / "b1.jpg")
    images = []
    for dt_id, rel in enumerate(["a1.jpg", "sub/a2.jpg", "b1.jpg", "c1.jpg"], start=1):
        img = _img(dt_id, str((pics / rel).parent))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": Path(rel).name,
            "local_path": pics / rel,
            "source_path": f"C:\\\\pics\\\\{Path(rel).name}",
        }))  # fmt: skip
    tags = complete_hierarchy([DtTag(1, "red"), DtTag(2, "blue")])
    links = [ImageTag(1, 1), ImageTag(2, 1), ImageTag(3, 2), ImageTag(4, 1)]
    await load_catalog(session, DarktableData(images, tags, links))
    return pics


async def _names(session: AsyncSession, f: ImageFilter) -> list[str]:
    return sorted(i.filename for i in (await search_images(session, f)).images)


async def test_missing_flag_filters_and_stats(session: AsyncSession, pics: Path) -> None:
    assert await mark_missing(session, [pics / "c1.jpg"]) == 1
    assert await mark_missing(session, [pics / "c1.jpg"]) == 0  # already flagged

    assert await _names(session, ImageFilter()) == ["a1.jpg", "a2.jpg", "b1.jpg"]
    assert await _names(session, ImageFilter(missing=MissingMode.ONLY)) == ["c1.jpg"]
    assert len(await _names(session, ImageFilter(missing=MissingMode.SHOW))) == 4
    assert (await catalog_stats(session)).missing == 1
    assert sum(f.images for f in await folder_counts(session)) == 3

    paths = await image_paths(session, ImageFilter(tags=("red",)))
    assert paths == sorted([pics / "a1.jpg", pics / "sub" / "a2.jpg"])


async def test_maintenance_flags_files_and_creates_thumbnails(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    progress = await run_maintenance(_factory(session), cache, DB, sizes=(64, 128), workers=2)
    assert (progress.total, progress.checked, progress.missing) == (4, 4, 1)
    assert (progress.newly_missing, progress.thumbnails_created) == (1, 6)
    # one folder per catalog, the files named by image id and size
    ids = {i.filename: i.id for i in (await search_images(session, ImageFilter())).images}
    assert thumbnail_path(cache, DB, ids["a1.jpg"], 128).is_file()
    assert len(list((cache / DB).rglob("*.webp"))) == 6

    # second run: nothing new; a restored file loses its flag
    Image.new("RGB", (8, 8)).save(pics / "c1.jpg")
    again = await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    assert (again.missing, again.found_again, again.thumbnails_created) == (0, 1, 1)
    assert (await catalog_stats(session)).missing == 0


async def test_first_check_renders_old_thumbnails_of_turned_images_again(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    turned = turned_jpeg(pics / "a1.jpg", (64, 32))
    ids = {i.filename: i.id for i in (await search_images(session, ImageFilter())).images}
    old = thumbnail_path(cache, DB, ids["a1.jpg"], 64)

    def cache_lying_thumbnail() -> None:
        """A thumbnail as cached before images were turned: current by its mtime."""
        old.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 32)).save(old, "WEBP")
        mtime = turned.stat().st_mtime_ns
        os.utime(old, ns=(mtime, mtime))

    cache_lying_thumbnail()
    await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    with Image.open(old) as img:
        assert img.size == (32, 64)
    assert upright_marker(cache, DB).exists()

    cache_lying_thumbnail()  # later runs leave cached thumbnails alone
    await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    with Image.open(old) as img:
        assert img.size == (64, 32)


def _with_lens_specification(path: Path) -> None:
    """Save ``path`` anew with only a ``LensSpecification`` (105 mm, f/1.4) in its EXIF."""
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0xA432] = tuple(
        IFDRational(n, d) for n, d in ((105, 1), (105, 1), (14, 10), (14, 10))
    )
    with Image.open(path) as img:
        img.load()
    img.save(path, exif=exif)


async def test_first_check_names_missing_lenses_from_the_files(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    for name in ("a1.jpg", "b1.jpg"):
        _with_lens_specification(pics / name)
    images = {i.filename: i for i in await session.scalars(select(CatalogImage))}
    images["b1.jpg"].lens = "Mein Objektiv"  # a lens the catalog knows stays
    await session.commit()

    progress = await run_maintenance(_factory(session), cache, DB, sizes=(), workers=2)
    assert progress.lenses_named == 1 and lens_marker(cache, DB).exists()
    session.expire_all()
    lenses = {i.filename: i.lens for i in await session.scalars(select(CatalogImage))}
    assert lenses == {
        "a1.jpg": "105mm F1.4",
        "a2.jpg": None,  # no EXIF lens
        "b1.jpg": "Mein Objektiv",
        "c1.jpg": None,  # missing file
    }

    _with_lens_specification(pics / "sub" / "a2.jpg")  # later runs leave lenses alone
    again = await run_maintenance(_factory(session), cache, DB, sizes=(), workers=2)
    assert again.lenses_named == 0


async def test_maintenance_prunes_thumbnails_of_images_gone_from_the_catalog(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    stale = thumbnail_path(cache, DB, 999_999, 64)  # e.g. left behind by a crash
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"x")
    files = file_thumbnail_path(cache, tmp_path / "gone.jpg", 256)  # folder view, file gone
    files.parent.mkdir(parents=True)
    files.write_bytes(b"x")

    progress = await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    assert progress.thumbnails_removed == 2
    assert not stale.exists() and not stale.parent.exists() and not files.exists()
    assert len(list((cache / DB).rglob("*.webp"))) == 3  # a1, a2, b1 stay


async def _wait(client: httpx2.AsyncClient, url: str, final: set[str] | None = None) -> dict:
    for _ in range(300):
        job = (await client.get(url)).json()
        if job["status"] in (final or set()) | {"done", "failed"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError(f"job did not finish: {url}")


async def test_thumbnail_viewer_maintenance_api(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(pics,),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/api/catalog/maintenance")).json() is None
        started = await client.post("/api/catalog/maintenance", json={})
        assert started.status_code == 202
        job = await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        assert job["status"] == "done", job["error"]
        assert (job["checked"], job["missing"], job["thumbnails_created"]) == (4, 1, 3)

        page = (await client.get("/api/catalog/images", params={"missing": "only"})).json()
        assert [(i["filename"], i["missing"]) for i in page["images"]] == [("c1.jpg", True)]
        assert (await client.get("/api/catalog/stats")).json()["missing"] == 1
        listing = await client.get("/api/catalog/missing.txt")
        assert listing.text == "C:\\\\pics\\\\c1.jpg\n"


async def test_duplicate_scan_of_catalog_and_delete(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path / "elsewhere",),  # catalog files need not lie below a root
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        ),
        cnn_factory=FakeCNN,  # type: ignore[arg-type]
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    app.state.yamm.duplicates.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        bad = await client.post("/api/duplicates/scan", json={"min_similarity": 2})
        assert bad.status_code == 422
        started = await client.post("/api/duplicates/scan", json={"tags": ["red"]})
        assert started.status_code == 202, started.text
        job = await _wait(client, f"/api/duplicates/jobs/{started.json()['id']}")
        assert job["status"] == "done", job["error"]
        assert job["kind"] == "duplicate_scan"
        result = job["result"]
        assert (result["image_count"], result["encoded"]) == (2, 2)  # c1.jpg is gone
        assert result["scope"] == "Katalog: alle Ordner · Tags: red"
        progress = job["progress"]
        assert (progress["phase"], progress["total"], progress["to_encode"]) == ("done", 2, 2)
        assert (progress["encoded"], progress["reused"], job["cancellable"]) == (2, 0, False)
        (group,) = result["groups"]
        assert [f["name"] for f in group] == ["a1.jpg", "a2.jpg"]  # larger image first
        ids = {f["name"]: f["image_id"] for f in group}
        stats = (await client.get("/api/duplicates/stats")).json()
        assert (stats["embeddings"], stats["unanalysed"]) == (2, 2)  # b1, c1 (not flagged)

        again = await client.post("/api/duplicates/scan", json={"folder": str(pics)})
        job = await _wait(client, f"/api/duplicates/jobs/{again.json()['id']}")
        assert job["result"]["encoded"] == 1  # only b1.jpg is new; a1/a2 are reused
        assert (job["progress"]["reused"], job["progress"]["encoded"]) == (2, 1)
        listed = (await client.get("/api/duplicates/jobs")).json()
        assert [j["id"] for j in listed] == [again.json()["id"], started.json()["id"]]

        # duplicates are deleted through the catalog: file into the trash, embedding gone
        body = {"image_ids": [ids["a2.jpg"]]}
        deleted = await client.post("/api/catalog/images/delete", json=body)
        assert deleted.status_code == 200, deleted.text
        assert not (pics / "sub" / "a2.jpg").exists()
        stats = (await client.get("/api/duplicates/stats")).json()
        assert (stats["embeddings"], stats["unanalysed"]) == (2, 1)  # a1 + b1; c1
        await app.state.yamm.duplicates.jobs.wait_idle()

    # a2.jpg left the catalog; c1.jpg is gone too, but only a check (maintenance) notices
    assert await _names(session, ImageFilter()) == ["a1.jpg", "b1.jpg", "c1.jpg"]


async def _set_variant_dirs(session: AsyncSession, dirs: list[str]) -> None:
    await session.execute(
        text(
            "INSERT INTO catalog_info (id, name, protect_files, variant_dirs)"
            " VALUES (1, 'T', false, :dirs)"
            " ON CONFLICT (id) DO UPDATE SET variant_dirs = EXCLUDED.variant_dirs"
        ),
        {"dirs": dirs},
    )


async def test_duplicate_scan_leaves_out_variants(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:

        async def scan() -> dict:
            started = await client.post("/api/duplicates/scan", json={"folder": str(pics)})
            job = await _wait(client, f"/api/duplicates/jobs/{started.json()['id']}")
            assert job["status"] == "done", job["error"]
            return job["result"]

        result = await scan()
        (group,) = result["groups"]  # a1.jpg and sub/a2.jpg look alike
        assert result["variant_pairs"] == 0
        ids = [f["image_id"] for f in group]

        # a variant folder: its images are no duplicates of each other
        await _set_variant_dirs(session, [str(pics)])
        result = await scan()
        assert (result["groups"], result["variant_pairs"]) == ([], 1)
        # only images below the same entry: sub/ alone does not cover a1.jpg
        await _set_variant_dirs(session, [str(pics / "sub"), f"{pics}2"])
        assert len((await scan())["groups"]) == 1
        await _set_variant_dirs(session, [])

        # a variant group of single images
        too_few = await client.post("/api/duplicates/variants", json={"image_ids": ids[:1]})
        assert too_few.status_code == 422
        marked = await client.post("/api/duplicates/variants", json={"image_ids": ids})
        assert marked.status_code == 200, marked.text
        assert marked.json()["images"] == 2
        # the tiles show the group
        tiles = await client.get("/api/catalog/images/by-id", params={"ids": ids})
        group_id = marked.json()["group_id"]
        assert [t["variant_group"] for t in tiles.json().values()] == [
            {"id": group_id, "size": 2}
        ] * 2
        result = await scan()
        assert (result["groups"], result["variant_pairs"]) == ([], 1)
        removed = await client.post("/api/duplicates/variants/remove", json={"image_ids": ids})
        assert removed.json() == {"removed": 2}
        tiles = await client.get("/api/catalog/images/by-id", params={"ids": ids})
        assert [t["variant_group"] for t in tiles.json().values()] == [None, None]
        assert len((await scan())["groups"]) == 1
        await app.state.yamm.duplicates.jobs.wait_idle()


async def test_filter_for_variants(session: AsyncSession, pics: Path) -> None:
    ids = {i.filename: i.id for i in await session.scalars(select(CatalogImage))}
    only = ImageFilter(variants_only=True)
    assert await _names(session, only) == []
    group = await mark_variants(session, [ids["b1.jpg"], ids["c1.jpg"]])
    assert await _names(session, only) == ["b1.jpg", "c1.jpg"]
    assert await _names(session, ImageFilter(variant_group_id=group.group_id)) == [
        "b1.jpg",
        "c1.jpg",
    ]
    # a variant folder counts with everything below it, not its neighbour "sub2"
    await _set_variant_dirs(session, [str(pics / "su"), str(pics / "sub")])
    assert await _names(session, only) == ["a2.jpg", "b1.jpg", "c1.jpg"]
    await _set_variant_dirs(session, [str(pics)])
    assert "a1.jpg" in await _names(session, only)


async def test_variant_groups_merge(session: AsyncSession, pics: Path) -> None:
    ids = {i.filename: i.id for i in (await search_images(session, ImageFilter())).images}
    first = await mark_variants(session, [ids["a1.jpg"], ids["a2.jpg"]])
    assert first.images == 2
    # b1 joins through a2: one group of three
    merged = await mark_variants(session, [ids["b1.jpg"], ids["a2.jpg"], 999_999])
    assert (merged.group_id, merged.images) == (first.group_id, 3)
    # two groups marked together become one (the lower number)
    assert await unmark_variants(session, [ids["b1.jpg"], ids["c1.jpg"]]) == 1
    other = await mark_variants(session, [ids["b1.jpg"], ids["c1.jpg"]])
    assert other.group_id != first.group_id
    joined = await mark_variants(session, [ids["a1.jpg"], ids["c1.jpg"]])
    assert (joined.group_id, joined.images) == (min(first.group_id, other.group_id), 4)
    groups = await variant_groups_of_images(session, ids.values())
    assert set(groups) == {ids[n] for n in ("a1.jpg", "a2.jpg", "b1.jpg", "c1.jpg")}
    assert set(groups.values()) == {joined}
    assert await variant_groups_of_images(session, []) == {}
    with pytest.raises(VariantError):
        await mark_variants(session, [ids["a1.jpg"], 999_999])


def _no_cnn() -> object:
    raise AssertionError("a scan by name must not load the CNN")


async def test_duplicate_scan_by_file_name(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    pics = tmp_path / "names"
    for folder in ("x", "y", "z"):
        (pics / folder).mkdir(parents=True)
    Image.new("RGB", (16, 12), "red").save(pics / "x" / "a.jpg")
    Image.new("RGB", (64, 48), "blue").save(pics / "y" / "A.JPG")  # same name, other case
    Image.new("RGB", (64, 48), "red").save(pics / "z" / "a.png")  # same name without extension
    Image.new("RGB", (64, 48), "red").save(pics / "z" / "b.jpg")
    images = []
    for dt_id, rel in enumerate(["x/a.jpg", "y/A.JPG", "z/a.png", "z/b.jpg"], start=1):
        img = _img(dt_id, str((pics / rel).parent))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": Path(rel).name,
            "local_path": pics / rel,
        }))  # fmt: skip
    await load_catalog(session, DarktableData(images, [], []))
    app = _app_on_session(session, tmp_path, test_database, _no_cnn, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:

        async def scan(body: dict) -> dict:
            started = await client.post("/api/duplicates/scan", json=body)
            assert started.status_code == 202, started.text
            job = await _wait(client, f"/api/duplicates/jobs/{started.json()['id']}")
            assert job["status"] == "done", job["error"]
            return job["result"]

        result = await scan({"match": "name"})
        assert (result["match"], result["image_count"], result["encoded"]) == ("name", 4, 0)
        assert result["scope"] == "Katalog: alle Ordner · gleicher Dateiname"
        # larger image first, like the visual scan
        assert [[f["path"] for f in g] for g in result["groups"]] == [
            [str(pics / "y" / "A.JPG"), str(pics / "x" / "a.jpg")]
        ]
        result = await scan({"match": "stem"})
        assert [len(g) for g in result["groups"]] == [3]
        # the scope limits the comparison as usual
        result = await scan({"match": "stem", "folder": str(pics / "z")})
        assert result["groups"] == []
        assert (await client.post("/api/duplicates/scan", json={"match": "x"})).status_code == 422
        await app.state.yamm.duplicates.jobs.wait_idle()


class SlowCNN(FakeCNN):
    def encode_image(self, image_file: Path) -> object:
        time.sleep(0.2)
        return super().encode_image(image_file)


async def test_cancel_a_running_scan_keeps_finished_embeddings(
    session: AsyncSession,
    pics: Path,
    tmp_path: Path,
    test_database: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from yamm.apps.duplicate_finder import service

    monkeypatch.setattr(service, "ENCODE_CHUNK", 1)  # store after every file
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        ),
        cnn_factory=SlowCNN,  # type: ignore[arg-type]
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.duplicates.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        job = (await client.post("/api/duplicates/scan", json={})).json()
        assert job["cancellable"] is True
        for _ in range(300):
            job = (await client.get(f"/api/duplicates/jobs/{job['id']}")).json()
            if (job["progress"] or {}).get("encoded", 0) >= 1:
                break
            await asyncio.sleep(0.02)
        assert job["progress"]["phase"] == "encoding" and job["progress"]["to_encode"] == 3
        assert job["progress"]["eta_seconds"] is not None
        cancelled = await client.post(f"/api/duplicates/jobs/{job['id']}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        job = await _wait(client, f"/api/duplicates/jobs/{job['id']}", {"cancelled"})
        assert job["result"] is None and job["cancellable"] is False
        again = await client.post(f"/api/duplicates/jobs/{job['id']}/cancel")
        assert again.status_code == 409
        stored = (await client.get("/api/duplicates/stats")).json()["embeddings"]
        assert 1 <= stored < 3  # what was encoded before the cancel stays stored
        await app.state.yamm.duplicates.jobs.wait_idle()


def _app_on_session(
    session: AsyncSession,
    tmp_path: Path,
    database: DatabaseSettings,
    cnn_factory: object = FakeCNN,
    *,
    auto_analyse: bool = True,
    analyse_thumbnails: bool = False,
) -> FastAPI:
    """An app whose requests and jobs all use the rolled-back test session."""
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            auto_analyse=auto_analyse,
            analyse_thumbnails=analyse_thumbnails,
        ),
        cnn_factory=cnn_factory,  # type: ignore[arg-type]
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    app.state.yamm.duplicates.session_factory = _factory(session)
    return app


async def _analyses(client: httpx2.AsyncClient) -> list[dict]:
    jobs = (await client.get("/api/duplicates/jobs")).json()
    return [j for j in jobs if j["kind"] == "duplicate_analysis"]


async def test_check_job_queues_the_analysis_of_new_images(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = _app_on_session(session, tmp_path, test_database)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        stats = (await client.get("/api/duplicates/stats")).json()
        assert stats == {"embeddings": 0, "unanalysed": 4, "available": True}

        started = await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        await app.state.yamm.jobs.wait_idle()
        (analysis,) = await _analyses(client)
        job = await _wait(client, f"/api/duplicates/jobs/{analysis['id']}")
        assert job["status"] == "done", job["error"]
        assert job["result"] == {"images": 3, "reused": 0, "encoded": 3, "unreadable": 0}
        assert job["progress"]["phase"] == "done"
        # c1.jpg is gone (flagged missing by the check): not counted as unanalysed
        stats = (await client.get("/api/duplicates/stats")).json()
        assert stats == {"embeddings": 3, "unanalysed": 0, "available": True}

        # started by hand: nothing left to do
        again = await client.post("/api/duplicates/analyse")
        assert again.status_code == 202, again.text
        job = await _wait(client, f"/api/duplicates/jobs/{again.json()['id']}")
        assert job["result"] == {"images": 3, "reused": 3, "encoded": 0, "unreadable": 0}
        await app.state.yamm.duplicates.jobs.wait_idle()


async def test_no_analysis_when_switched_off_or_without_ml(
    session: AsyncSession,
    pics: Path,
    tmp_path: Path,
    test_database: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        started = await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        await app.state.yamm.jobs.wait_idle()
        assert await _analyses(client) == []

    from yamm.apps.duplicate_finder import api as dup_api

    monkeypatch.setattr(dup_api, "ml_installed", lambda: False)
    app = _app_on_session(session, tmp_path, test_database, dup_api.default_cnn_factory)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/api/duplicates/stats")).json()["available"] is False
        refused = await client.post("/api/duplicates/analyse")
        assert refused.status_code == 503 and "uv sync --extra ml" in refused.text
        started = await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        await app.state.yamm.jobs.wait_idle()
        assert await _analyses(client) == []  # silently skipped


async def test_cancel_an_analysis_keeps_finished_embeddings(
    session: AsyncSession,
    pics: Path,
    tmp_path: Path,
    test_database: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from yamm.apps.duplicate_finder import service

    monkeypatch.setattr(service, "ENCODE_CHUNK", 1)  # store after every file
    app = _app_on_session(session, tmp_path, test_database, SlowCNN)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        job = (await client.post("/api/duplicates/analyse")).json()
        assert job["cancellable"] is True
        for _ in range(300):
            job = (await client.get(f"/api/duplicates/jobs/{job['id']}")).json()
            if (job["progress"] or {}).get("encoded", 0) >= 1:
                break
            await asyncio.sleep(0.02)
        assert job["progress"]["phase"] == "encoding" and job["progress"]["to_encode"] == 3
        await client.post(f"/api/duplicates/jobs/{job['id']}/cancel")
        job = await _wait(client, f"/api/duplicates/jobs/{job['id']}", {"cancelled"})
        assert job["status"] == "cancelled"
        stored = (await client.get("/api/duplicates/stats")).json()
        assert 1 <= stored["embeddings"] < 3
        assert stored["unanalysed"] == 4 - stored["embeddings"]
        await app.state.yamm.duplicates.jobs.wait_idle()


def test_auto_analyse_setting() -> None:
    assert ThumbnailViewerSettings.from_config({}).auto_analyse is True
    off = {"Duplicates": {"AutoAnalyse": "Off"}}
    assert ThumbnailViewerSettings.from_config(off).auto_analyse is False
    assert ThumbnailViewerSettings().auto_analyse is False  # apps built in code


def test_unreachable_folders_are_grouped_by_their_topmost_missing_folder(tmp_path: Path) -> None:
    from yamm.apps.thumbnail_viewer.catalog import UnreachableFolder, _unreachable

    (tmp_path / "here").mkdir()
    gone = tmp_path / "drive"
    counts = [
        (str(tmp_path / "here"), 5),  # reachable
        (str(gone / "a"), 2),
        (str(gone / "a" / "b"), 3),
        (str(gone / "c"), 1),
        ("C:\\Bilder", 4),  # not a path of this system: ignored
    ]
    assert _unreachable(counts) == [UnreachableFolder(str(gone), 6)]


async def test_stats_name_unreachable_folders(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    gone = tmp_path / "not-mounted"
    await load_catalog(
        session, DarktableData([_img(1, str(gone / "x")), _img(2, str(gone / "y"))], [], [])
    )
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/api/catalog/stats")).json()["unreachable"] == []  # not checked
        started = await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        await _wait(client, f"/api/catalog/maintenance/{started.json()['id']}")
        stats = (await client.get("/api/catalog/stats")).json()
        assert stats["missing"] == 2
        assert stats["unreachable"] == [{"path": str(gone), "images": 2}]
        assert stats["in_container"] is False
        await app.state.yamm.jobs.wait_idle()


async def test_duplicate_scan_with_the_catalog_filter(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        # only the folder itself: a2.jpg lies in a sub-folder, so no pair
        body = {"filter": {"folder": str(pics), "recursive": False}}
        job = (await client.post("/api/duplicates/scan", json=body)).json()
        assert job["scope"] == f"Katalog: {pics} (ohne Unterordner)"
        job = await _wait(client, f"/api/duplicates/jobs/{job['id']}")
        assert job["status"] == "done", job["error"]
        assert (job["result"]["image_count"], job["result"]["groups"]) == (2, [])

        body = {"filter": {"folder": str(pics), "recursive": True, "min_rating": 1}}
        job = (await client.post("/api/duplicates/scan", json=body)).json()
        job = await _wait(client, f"/api/duplicates/jobs/{job['id']}")
        assert job["result"]["scope"] == f"Katalog: {pics} · ★ ≥ 1"
        assert [[f["name"] for f in g] for g in job["result"]["groups"]] == [["a1.jpg", "a2.jpg"]]

        # older requests (folder and tags only) still work
        job = (await client.post("/api/duplicates/scan", json={"tags": ["red"]})).json()
        assert job["scope"] == "Katalog: alle Ordner · Tags: red"
        await _wait(client, f"/api/duplicates/jobs/{job['id']}")
        await app.state.yamm.duplicates.jobs.wait_idle()


async def _damage(session: AsyncSession) -> dict[str, str | None]:
    rows = await session.execute(select(CatalogImage.filename, CatalogImage.file_damage))
    return dict(rows.all())


async def test_maintenance_flags_damaged_files(
    session: AsyncSession, pics: Path, tmp_path: Path
) -> None:
    truncated_jpeg(pics / "b1.jpg")
    (pics / "sub" / "a2.jpg").write_bytes(b"no image")
    cache = tmp_path / "cache"

    progress = await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    assert (progress.truncated, progress.thumbnail_errors, progress.damage_changed) == (1, 1, 2)
    damage = await _damage(session)
    assert (damage["a1.jpg"], damage["a2.jpg"], damage["b1.jpg"]) == (
        None,
        DAMAGE_UNREADABLE,
        DAMAGE_TRUNCATED,
    )
    assert await _names(session, ImageFilter(damaged_only=True)) == ["a2.jpg", "b1.jpg"]
    assert (await catalog_stats(session)).damaged == 2
    # jobs that decode the files leave the unreadable one out
    readable = await image_paths(session, ImageFilter(skip_unreadable=True))
    assert readable == [pics / "a1.jpg", pics / "b1.jpg"]  # c1.jpg is missing

    # a replaced file is decoded again and loses the flag; the truncated one keeps it
    Image.new("RGB", (32, 24), "red").save(pics / "sub" / "a2.jpg")
    again = await run_maintenance(_factory(session), cache, DB, sizes=(64,), workers=2)
    assert (again.truncated, again.thumbnail_errors, again.damage_changed) == (0, 0, 1)
    damage = await _damage(session)
    assert (damage["a2.jpg"], damage["b1.jpg"]) == (None, DAMAGE_TRUNCATED)
    assert (await catalog_stats(session)).damaged == 1


async def test_thumbnail_request_flags_damaged_files(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    truncated_jpeg(pics / "b1.jpg")
    (pics / "sub" / "a2.jpg").write_bytes(b"no image")
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        page = (await client.get("/api/catalog/images")).json()
        ids = {i["filename"]: i["id"] for i in page["images"]}
        assert all(i["file_damage"] is None for i in page["images"])

        thumb = await client.get(f"/api/catalog/images/{ids['b1.jpg']}/thumbnail")
        assert thumb.status_code == 200  # truncated: a thumbnail all the same
        broken = await client.get(f"/api/catalog/images/{ids['a2.jpg']}/thumbnail")
        assert broken.status_code == 415

        page = (await client.get("/api/catalog/images", params={"damaged": True})).json()
        found = {i["filename"]: (i["file_damage"], i["file_error"]) for i in page["images"]}
        assert found["b1.jpg"] == (DAMAGE_TRUNCATED, "image file is truncated")
        assert found["a2.jpg"][0] == DAMAGE_UNREADABLE
        assert found["a2.jpg"][1].startswith("UnidentifiedImageError")
        assert (await client.get("/api/catalog/stats")).json()["damaged"] == 2
        stats = (await client.get("/api/duplicates/stats")).json()
        assert stats["unanalysed"] == 3  # all but the unreadable one

        # upscaling refuses unreadable files by name
        refused = await client.post("/api/upscale", json={"image_ids": [ids["a2.jpg"]]})
        assert refused.status_code == 422 and "a2.jpg" in refused.text


async def test_removed_images_lose_their_thumbnails(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    app = _app_on_session(session, tmp_path, test_database, auto_analyse=False)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        page = (await client.get("/api/catalog/images")).json()
        ids = {i["filename"]: i["id"] for i in page["images"]}
        for size in (256, 512):
            thumb = await client.get(f"/api/catalog/images/{ids['a1.jpg']}/thumbnail?size={size}")
            assert thumb.status_code == 200
        cache = tmp_path / "cache"
        made = [thumbnail_path(cache, DB, ids["a1.jpg"], size) for size in (256, 512)]
        assert all(p.is_file() for p in made)

        body = {"image_ids": [ids["a1.jpg"]]}
        removed = await client.post("/api/catalog/images/remove", json=body)
        assert removed.json()["removed"] == 1
        assert not any(p.exists() for p in made)


class ReadingCNN(FakeCNN):
    """Remembers the files the analysis reads."""

    read: ClassVar[list[Path]] = []

    def encode_image(self, image_file: Path) -> object:
        self.read.append(Path(image_file))
        return self._vec("x")


async def test_analysis_reads_the_thumbnails(
    session: AsyncSession, pics: Path, tmp_path: Path, test_database: DatabaseSettings
) -> None:
    ReadingCNN.read.clear()
    app = _app_on_session(
        session, tmp_path, test_database, ReadingCNN, auto_analyse=False, analyse_thumbnails=True
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        started = await client.post("/api/duplicates/analyse")
        job = await _wait(client, f"/api/duplicates/jobs/{started.json()['id']}")
        assert job["result"] == {"images": 3, "reused": 0, "encoded": 3, "unreadable": 0}
        await app.state.yamm.duplicates.jobs.wait_idle()
    # rendered on demand into the cache; the embeddings belong to the image files
    cache = tmp_path / "cache"
    assert len(ReadingCNN.read) == 3
    assert all(p.is_relative_to(cache) and p.name.endswith("_256.webp") for p in ReadingCNN.read)
    stored = set(await session.execute(select(ImageEmbedding.file_path, ImageEmbedding.model_name)))
    model = "resnet50_layer3_gem@thumb256"  # kept apart from embeddings of the files
    assert stored == {(str(pics / n), model) for n in ("a1.jpg", "sub/a2.jpg", "b1.jpg")}
