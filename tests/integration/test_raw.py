"""Camera RAW files in the catalog: display, folder import, folder watch, Darktable."""

import asyncio
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import (
    CameraData,
    DtImage,
    DtTag,
    ImageTag,
    TextMetadata,
)
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.audit import UNLISTED, UNPAIRED, audit_catalog
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.folder_import import import_folder
from yamm.apps.thumbnail_viewer.maintenance import run_maintenance
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
    CatalogTag,
)
from yamm.apps.thumbnail_viewer.moving import plan_moves
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.splitting import groups_of, plan_split
from yamm.apps.thumbnail_viewer.thumbnail_cache import thumbnail_path
from yamm.apps.thumbnail_viewer.watch import _known_paths, new_files
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from ..raw import make_dng, require_raw
from .catalog_data import clear_catalog

XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF
 xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<rdf:Description rdf:about="" xmp:Rating="4">
<dc:subject><rdf:Bag><rdf:li>Natur</rdf:li></rdf:Bag></dc:subject>
</rdf:Description></rdf:RDF></x:xmpmeta>"""


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    require_raw()
    await clear_catalog(session)
    root = tmp_path / "media"
    root.mkdir()
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


async def _add(session: AsyncSession, path: Path) -> int:
    """Add a catalog entry for ``path`` as the Darktable import leaves one."""
    image = CatalogImage(
        path=str(path), source_path=str(path), folder=str(path.parent), filename=path.name
    )
    session.add(image)
    await session.commit()
    return image.id


async def test_raw_entry_gets_thumbnail_and_display_copy(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    path = make_dng(root / "IMG_0042.DNG", size=(64, 48), preview=(64, 48))
    image_id = await _add(session, path)

    thumb = await client.get(f"/api/catalog/images/{image_id}/thumbnail", params={"size": 256})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"

    url = f"/api/catalog/images/{image_id}/file"
    shown = await client.get(url, params={"display": True})
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    original = await client.get(url)
    assert original.content == path.read_bytes()  # the RAW file itself, e.g. to download


def _kind(client: httpx2.AsyncClient, kind: CatalogKind) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, kind=kind)


async def _import(client: httpx2.AsyncClient, folder: Path) -> dict:
    job = (await client.post("/api/catalog/import/folder", json={"folder": str(folder)})).json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            # the check queued behind the import shares the test's session
            await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
            return job["result"]
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


def _shoot(folder: Path) -> Path:
    """A RAW file with its XMP sidecar and a plain JPEG next to it."""
    folder.mkdir(parents=True)
    raw = make_dng(folder / "IMG_0001.DNG", size=(64, 48), orientation=6)
    (folder / "IMG_0001.DNG.xmp").write_text(XMP)
    Image.new("RGB", (20, 10), "green").save(folder / "other.jpg")
    return raw


async def test_folder_import_reads_raw_files_in_a_photo_catalog(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    raw = _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (2, 0)
    image = await session.scalar(select(CatalogImage).where(CatalogImage.path == str(raw)))
    assert image is not None and image.media_type == "image"
    assert (image.width, image.height) == (48, 64)
    assert image.taken_at == datetime(2026, 5, 4, 12, 30, 15) and image.taken_source == "exif"
    assert (image.camera_model, image.lens, image.iso) == ("Testcam", "YAMM 50mm F2.8", 400)
    assert image.rating == 4
    page = (await client.get("/api/catalog/images", params={"tags": "Natur"})).json()
    assert [i["filename"] for i in page["images"]] == ["IMG_0001.DNG"]


async def test_folder_import_skips_raw_files_without_the_feature(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.GENERATIVE)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (1, 1)
    names = set(await session.scalars(select(CatalogImage.filename)))
    assert names == {"other.jpg"}


async def test_folder_import_skips_raw_files_without_the_extra(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kind(client, CatalogKind.PHOTO)
    monkeypatch.setattr("yamm.apps.thumbnail_viewer.folder_import.raw_installed", lambda: False)
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    _shoot(folder)
    result = await _import(client, folder)
    assert (result["imported"], result["skipped_raw"]) == (1, 1)


async def test_folder_view_lists_raw_files_by_the_catalog_type(
    client: httpx2.AsyncClient,
) -> None:
    folder = client.root / "shoot"  # type: ignore[attr-defined]
    raw = _shoot(folder)

    async def listed() -> tuple[set[str], int]:
        files = (await client.get("/api/images", params={"path": str(folder)})).json()
        dirs = (await client.get("/api/dirs", params={"path": str(client.root)})).json()  # type: ignore[attr-defined]
        return {f["name"] for f in files}, dirs[0]["image_count"]

    _kind(client, CatalogKind.PHOTO)
    assert await listed() == ({"IMG_0001.DNG", "other.jpg"}, 2)
    shown = await client.get("/api/image", params={"path": str(raw), "display": True})
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    exif = (await client.get("/api/exif", params={"path": str(raw)})).json()
    assert exif["camera_model"] == "Testcam"

    _kind(client, CatalogKind.GENERATIVE)
    assert await listed() == ({"other.jpg"}, 1)
    assert (await client.get("/api/thumbnail", params={"path": str(raw)})).status_code == 404


def test_folder_watch_finds_raw_files_only_when_allowed(tmp_path: Path) -> None:
    require_raw()
    raw = make_dng(tmp_path / "a.nef")
    assert new_files(tmp_path, set(), settle=-10) == []
    assert new_files(tmp_path, set(), settle=-10, raw=True) == [raw]


async def test_stats_and_status_report_raw(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/catalog/stats")).json()["raw"] is True
    _kind(client, CatalogKind.PHOTO)
    checks = {c["key"]: c for c in (await client.get("/api/status")).json()["checks"]}
    assert checks["raw"]["level"] == "ok" and "LibRaw" in checks["raw"]["detail"]
    _kind(client, CatalogKind.GENERATIVE)
    checks = {c["key"]: c for c in (await client.get("/api/status")).json()["checks"]}
    assert "raw" not in checks


def _dt(dt_id: int, name: str) -> DtImage:
    path = Path("/photos") / name
    return DtImage(
        id=dt_id,
        film_id=1,
        filename=name,
        version=0,
        source_path=str(path),
        local_path=path,
        width=None,
        height=None,
        taken_at=None,
        imported_at=None,
        changed_at=None,
        rating=0,
        rejected=False,
        color_labels=(),
        camera=CameraData(),
        texts=TextMetadata(),
    )


async def test_darktable_import_skips_raw_images_without_the_feature(
    session: AsyncSession,
) -> None:
    await clear_catalog(session)
    known = DarktableData([_dt(1, "old.nef")], [], [])
    await import_darktable(session, known)  # imported while the catalog had RAW files
    data = DarktableData([_dt(1, "old.nef"), _dt(2, "new.cr3"), _dt(3, "a.jpg")], [], [])
    report = await import_darktable(session, data, raw=False)
    assert (report.images, report.existing_images, report.skipped_raw) == (1, 1, 1)
    assert report.removed == 0
    names = set(await session.scalars(select(CatalogImage.filename)))
    assert names == {"old.nef", "a.jpg"}  # the type deletes nothing


def _xmp(rating: int, tag: str) -> str:
    return XMP.replace('xmp:Rating="4"', f'xmp:Rating="{rating}"').replace("Natur", tag)


def _jpeg(path: Path, colour: str = "green") -> Path:
    Image.new("RGB", (40, 30), colour).save(path, "JPEG")
    return path


async def _entries(session: AsyncSession) -> list[CatalogImage]:
    session.expire_all()
    return list(await session.scalars(select(CatalogImage).order_by(CatalogImage.id)))


async def _image_out(client: httpx2.AsyncClient, image_id: int) -> dict:
    found = await client.get("/api/catalog/images/by-id", params={"ids": [image_id]})
    return found.json()[str(image_id)]


async def test_raw_and_jpeg_become_one_entry(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder: Path = client.root / "shoot"  # type: ignore[attr-defined]
    folder.mkdir()
    raw = make_dng(folder / "IMG_0001.dng", size=(64, 48))
    (folder / "IMG_0001.dng.xmp").write_text(_xmp(4, "Natur"))
    jpeg = _jpeg(folder / "img_0001.JPG")
    (folder / "img_0001.JPG.xmp").write_text(_xmp(2, "Urlaub"))
    result = await _import(client, folder)
    assert (result["imported"], result["paired"]) == (1, 1)
    [image] = await _entries(session)
    assert (image.path, image.companion_path) == (str(raw), str(jpeg))
    assert image.rating == 4 and image.camera_model == "Testcam"  # the RAW file leads
    assert (image.width, image.height) == (64, 48)

    out = await _image_out(client, image.id)
    assert out["raw"] is True and sorted(out["tags"]) == ["Natur", "Urlaub"]
    assert out["companion"] == {
        "path": str(jpeg),
        "filename": "img_0001.JPG",
        "size": jpeg.stat().st_size,
    }
    # the thumbnail and the display copy show the camera's JPEG (green, not the blue preview)
    thumb = await client.get(f"/api/catalog/images/{image.id}/thumbnail")
    with Image.open(io.BytesIO(thumb.content)) as img:
        red, green, blue = img.convert("RGB").getpixel((5, 5))  # type: ignore[misc]
        assert green > red and green > blue
    shown = await client.get(f"/api/catalog/images/{image.id}/file", params={"display": True})
    assert shown.headers["content-type"] == "image/jpeg" and shown.content == jpeg.read_bytes()
    assert (await client.get(f"/api/catalog/images/{image.id}/file")).content == raw.read_bytes()

    again = await _import(client, folder)  # a repeated import adds nothing
    assert (again["imported"], again["already_known"], again["paired"]) == (0, 1, 0)


async def test_an_imported_jpeg_becomes_the_pair(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder: Path = client.root / "shoot"  # type: ignore[attr-defined]
    folder.mkdir()
    jpeg = _jpeg(folder / "IMG_0002.JPG")
    await _import(client, folder)
    [first] = await _entries(session)
    first.rating, first.title = 5, "Am Meer"
    await session.commit()
    edit = await client.post(
        "/api/catalog/tagging", json={"image_ids": [first.id], "add": ["Meer"]}
    )
    assert edit.status_code < 300, edit.text

    raw = make_dng(folder / "IMG_0002.DNG")
    (folder / "IMG_0002.DNG.xmp").write_text(_xmp(1, "Natur"))
    result = await _import(client, folder)
    assert (result["imported"], result["paired"]) == (0, 1)
    [image] = await _entries(session)
    assert image.id == first.id and (image.path, image.companion_path) == (str(raw), str(jpeg))
    assert (image.filename, image.source_path) == ("IMG_0002.DNG", str(raw))
    assert (image.rating, image.title) == (5, "Am Meer")  # YAMM's data stays
    assert image.camera_model == "Testcam" and image.taken_source == "exif"
    assert sorted((await _image_out(client, image.id))["tags"]) == ["Meer", "Natur"]


async def test_a_raw_entry_gets_its_jpeg_later(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder: Path = client.root / "shoot"  # type: ignore[attr-defined]
    folder.mkdir()
    raw = make_dng(folder / "IMG_0003.DNG")
    await _import(client, folder)
    jpeg = _jpeg(folder / "IMG_0003.jpg")
    (folder / "IMG_0003.jpg.xmp").write_text(_xmp(3, "Urlaub"))
    # as the folder watch does: only the new file
    state = client.state  # type: ignore[attr-defined]
    progress = await import_folder(state.session_factory, folder, files=[jpeg], raw=True)
    assert (progress.imported, progress.paired) == (0, 1)
    [image] = await _entries(session)
    assert (image.path, image.companion_path) == (str(raw), str(jpeg))
    assert (await _image_out(client, image.id))["tags"] == ["Urlaub"]
    # the watch knows the JPEG now
    known = await _known_paths(session, folder)
    assert new_files(folder, known, settle=-10, raw=True) == []


async def test_ambiguous_names_and_two_entries_stay_single(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _kind(client, CatalogKind.PHOTO)
    folder: Path = client.root / "shoot"  # type: ignore[attr-defined]
    folder.mkdir()
    make_dng(folder / "x.dng")
    make_dng(folder / "x.nef")
    _jpeg(folder / "x.jpg")
    result = await _import(client, folder)
    assert (result["imported"], result["paired"], result["ambiguous"]) == (3, 0, 1)

    (folder / "x.nef").unlink()  # now a pair on disk, but two catalog entries
    result = await _import(client, folder)
    assert (result["imported"], result["paired"], result["unpaired"]) == (0, 0, 1)
    assert all(i.companion_path is None for i in await _entries(session))


def _dt_member(dt_id: int, name: str, group: int, rating: int = 0, version: int = 0) -> DtImage:
    return replace(_dt(dt_id, name), group_id=group, rating=rating, version=version)


async def test_darktable_groups_of_raw_and_jpeg_become_pairs(session: AsyncSession) -> None:
    await clear_catalog(session)
    tags = [DtTag(id=7, path="Urlaub")]
    images = [
        _dt_member(1, "IMG_1.NEF", 1, rating=3),
        _dt_member(2, "IMG_1.JPG", 1, rating=5),  # its rating is dropped
        _dt_member(3, "IMG_2.NEF", 3),
        _dt_member(4, "IMG_2.NEF", 3, version=1),  # versions: no pair
        _dt_member(5, "IMG_2.JPG", 3),
    ]
    data = DarktableData(images, tags, [ImageTag(image_id=2, tag_id=7)])
    report = await import_darktable(session, data)
    assert (report.images, report.paired, report.pair_conflicts) == (4, 1, ("IMG_1.NEF",))
    entries = await _entries(session)
    pair = next(i for i in entries if i.darktable_id == 1)
    assert pair.companion_path == "/photos/IMG_1.JPG" and pair.rating == 3
    tag_names = await session.scalars(
        select(CatalogTag.path).join(CatalogImageTag).where(CatalogImageTag.image_id == pair.id)
    )
    assert list(tag_names) == ["Urlaub"]
    assert {i.darktable_id for i in entries} == {1, 3, 4, 5}

    again = await import_darktable(session, data)  # the JPEG counts as existing
    assert (again.images, again.existing_images) == (0, 5)


async def _pair(client: httpx2.AsyncClient, session: AsyncSession, folder: Path) -> CatalogImage:
    """Import a RAW+JPEG pair with a sidecar for each and one named after both."""
    _kind(client, CatalogKind.PHOTO)
    folder.mkdir(parents=True)
    make_dng(folder / "IMG_7.CR2")  # a DNG under another RAW name: LibRaw reads it anyway
    (folder / "IMG_7.CR2.xmp").write_text(_xmp(4, "Natur"))
    _jpeg(folder / "IMG_7.JPG")
    (folder / "IMG_7.JPG.xmp").write_text(_xmp(2, "Urlaub"))
    (folder / "IMG_7.xmp").write_text(_xmp(1, "Alt"))
    _jpeg(folder / "other.jpg")
    result = await _import(client, folder)
    assert result["paired"] == 1, result
    entries = [i for i in await _entries(session) if i.companion_path]
    assert len(entries) == 1
    return entries[0]


async def _run(client: httpx2.AsyncClient, response: httpx2.Response) -> dict:
    assert response.status_code == 202, response.text
    job = response.json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


@pytest.mark.parametrize("named", ["IMG_7.CR2", "IMG_7.JPG"])
async def test_moving_either_file_moves_the_pair(
    client: httpx2.AsyncClient, session: AsyncSession, named: str
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    (root / "b").mkdir()
    body = {"sources": [str(root / "a" / named)], "target": str(root / "b")}
    # what the preview lists (the preview itself rolls back the test's shared session)
    (move,) = plan_moves([root / "a" / named], root / "b")
    assert move.partner is not None
    moved = {move.source.name, move.partner[0].name, *(a.name for a, _ in move.sidecars)}
    assert moved == {"IMG_7.CR2", "IMG_7.JPG", "IMG_7.CR2.xmp", "IMG_7.JPG.xmp", "IMG_7.xmp"}
    await _run(client, await client.post("/api/files/move", json=body))
    assert sorted(p.name for p in (root / "a").iterdir()) == ["other.jpg"]
    assert sorted(p.name for p in (root / "b").iterdir()) == [
        "IMG_7.CR2",
        "IMG_7.CR2.xmp",
        "IMG_7.JPG",
        "IMG_7.JPG.xmp",
        "IMG_7.xmp",
    ]
    await session.refresh(image)
    assert image.path == str(root / "b" / "IMG_7.CR2")
    assert image.companion_path == str(root / "b" / "IMG_7.JPG")
    assert image.folder == str(root / "b") and not image.missing


async def test_renaming_the_folder_moves_the_companion_path(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    body = {"sources": [str(root / "a")], "name": "c"}
    await _run(client, await client.post("/api/files/move", json=body))
    await session.refresh(image)
    assert image.companion_path == str(root / "c" / "IMG_7.JPG")


async def test_deleting_a_pair_moves_both_files_and_all_sidecars(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    response = await client.post("/api/catalog/images/delete", json={"image_ids": [image.id]})
    assert response.status_code == 200, response.text
    assert sorted(p.name for p in (root / "a").iterdir()) == ["other.jpg"]
    trashed = {p.name for p in (tmp_path / "trash").rglob("*") if p.is_file()}
    assert trashed == {"IMG_7.CR2", "IMG_7.CR2.xmp", "IMG_7.JPG", "IMG_7.JPG.xmp", "IMG_7.xmp"}
    assert [i.filename for i in await _entries(session)] == ["other.jpg"]


async def test_removing_a_pair_keeps_the_jpeg_out_of_the_watch(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    response = await client.post("/api/catalog/images/remove", json={"image_ids": [image.id]})
    assert response.status_code == 200, response.text
    assert (root / "a" / "IMG_7.JPG").exists()  # files stay
    known = await _known_paths(session, root / "a")
    assert new_files(root / "a", known, settle=-10, raw=True) == []


async def test_upscaling_a_raw_entry_is_refused(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    response = await client.post("/api/upscale", json={"image_ids": [image.id]})
    assert response.status_code == 422 and "RAW" in response.json()["detail"]


async def test_catalog_check_drops_a_vanished_companion(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    image = await _pair(client, session, root / "a")
    database = client.state.catalog.database  # type: ignore[attr-defined]
    await run_maintenance(_factory(session), tmp_path / "cache", database, sizes=(64,))
    (root / "a" / "IMG_7.JPG").unlink()
    progress = await run_maintenance(_factory(session), tmp_path / "cache", database, sizes=(64,))
    assert progress.companions_dropped == 1
    await session.refresh(image)
    assert image.companion_path is None and not image.missing
    # the next check renders the RAW preview (blue) instead of the JPEG
    await run_maintenance(_factory(session), tmp_path / "cache", database, sizes=(64,))
    thumb = thumbnail_path(tmp_path / "cache", database, image.id, 64)
    with Image.open(thumb) as img:
        red, green, blue = img.convert("RGB").getpixel((5, 5))  # type: ignore[misc]
        assert blue > red and blue > green


async def test_audit_knows_companions_and_reports_unpaired(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    await _pair(client, session, root / "a")
    folder = root / "b"
    folder.mkdir()
    make_dng(folder / "x.nef")
    make_dng(folder / "x.dng")  # ambiguous at the import: three entries
    _jpeg(folder / "x.jpg")
    await _import(client, folder)
    (folder / "x.dng").unlink()  # now x.nef and x.jpg are a pair on disk, two entries
    await session.execute(delete(CatalogImage).where(CatalogImage.filename == "x.dng"))
    await session.commit()
    report = await audit_catalog(_factory(session), raw=True)
    assert UNLISTED not in report.findings or report.findings[UNLISTED].count == 0
    assert report.findings[UNPAIRED].samples == [str(folder / "x.nef")]
    assert report.clean  # a hint only


def test_splitting_moves_a_pair_as_one_image(tmp_path: Path) -> None:
    for number in (1, 2):
        (tmp_path / f"0{number}_bilder").mkdir()
    first = tmp_path / "01_bilder"
    for name in ("a", "b"):
        make_dng(first / f"{name}.NEF")
        _jpeg(first / f"{name}.jpg")
        (first / f"{name}.NEF.xmp").write_text("<x/>")
    groups, others = groups_of(first)
    assert others == 0 and [len(g.images) for g in groups] == [1, 1]
    assert {p.name for p in groups[0].sidecars} == {"a.NEF", "a.NEF.xmp"}
    plan = plan_split(tmp_path, limit=1)
    assert plan.images == 1  # one pair moves, counted once
    (transfer,) = plan.transfers
    assert {p.name for p in (*transfer.group.images, *transfer.group.sidecars)} == {
        "b.jpg",
        "b.NEF",
        "b.NEF.xmp",
    }


async def test_a_pair_shows_its_raw_preview_on_request(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    image = await _pair(client, session, client.root / "shoot")  # type: ignore[attr-defined]
    url = f"/api/catalog/images/{image.id}/file"
    jpeg = await client.get(url, params={"display": True})
    assert jpeg.headers["content-type"] == "image/jpeg"
    preview = await client.get(url, params={"display": True, "raw": True})
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/webp"


async def test_filter_only_raw(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    raw_id = await _add(session, make_dng(root / "a.NEF"))
    await _add(session, _jpeg(root / "b.jpg"))
    ids = (await client.get("/api/catalog/images/ids", params={"media": "raw"})).json()["ids"]
    assert ids == [raw_id]
    body = {"filter": {"media": "raw"}, "name": "Nur RAW"}
    saved = await client.post("/api/catalog/collections", json=body)
    assert saved.status_code == 201, saved.text


async def test_detaching_the_companion_makes_a_second_entry(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    image = await _pair(client, session, client.root / "shoot")  # type: ignore[attr-defined]
    image.title, image.color_labels = "Leuchtturm", [1]
    await session.commit()
    pair_id, jpeg_path = image.id, image.companion_path
    other = next(i for i in await _entries(session) if not i.companion_path)

    done = await client.post(
        "/api/catalog/images/detach-companion", json={"image_ids": [pair_id, other.id]}
    )
    assert done.status_code == 200, done.text
    [detached] = done.json()["detached"]
    assert detached["raw_id"] == pair_id
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    entries = {i.id: i for i in await _entries(session)}
    raw, jpeg = entries[pair_id], entries[detached["jpeg_id"]]
    assert raw.companion_path is None
    assert (jpeg.path, jpeg.filename, jpeg.width, jpeg.height) == (
        jpeg_path,
        "IMG_7.JPG",
        40,
        30,
    )
    assert (jpeg.rating, jpeg.title, jpeg.color_labels) == (raw.rating, "Leuchtturm", [1])
    assert jpeg.camera_model == "Testcam"
    raw_tags = sorted((await _image_out(client, pair_id))["tags"])
    assert sorted((await _image_out(client, jpeg.id))["tags"]) == raw_tags
    assert (await _image_out(client, pair_id))["companion"] is None


async def test_joining_two_entries_to_a_pair(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    raw_id = await _add(session, make_dng(root / "IMG_9.ARW"))
    jpeg_path = _jpeg(root / "img_9.jpg")
    jpeg_id = await _add(session, jpeg_path)
    entries = {i.id: i for i in await _entries(session)}
    entries[raw_id].rating = 3
    entries[jpeg_id].rating, entries[jpeg_id].title = 5, "Abendrot"
    await session.commit()
    for image_id, tag in ((raw_id, "Natur"), (jpeg_id, "Urlaub")):
        tagged = await client.post(
            "/api/catalog/tagging", json={"image_ids": [image_id], "add": [tag]}
        )
        assert tagged.status_code < 300, tagged.text

    joined = await client.post(
        "/api/catalog/images/join-pair", json={"image_ids": [jpeg_id, raw_id]}
    )
    assert joined.status_code == 200, joined.text
    assert joined.json() == {"image_id": raw_id, "dropped_id": jpeg_id}
    [image] = await _entries(session)
    assert (image.id, image.companion_path) == (raw_id, str(jpeg_path))
    assert (image.rating, image.title) == (3, "Abendrot")  # the RAW entry wins, gaps filled
    assert sorted((await _image_out(client, raw_id))["tags"]) == ["Natur", "Urlaub"]
    removed = await session.scalars(select(CatalogRemovedFile.path))
    assert str(jpeg_path) not in set(removed)  # the folder watch may see it as known


@pytest.mark.parametrize(
    ("names", "reason"),
    [
        (("IMG_1.DNG", "IMG_2.JPG"), "gleich heißen"),
        (("IMG_1.JPG", "IMG_1.jpeg"), "RAW-Datei und ein JPEG"),
    ],
)
async def test_joining_refuses_what_is_no_pair(
    client: httpx2.AsyncClient, session: AsyncSession, names: tuple[str, str], reason: str
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    ids = []
    for name in names:
        path = root / name
        if name.endswith(".DNG"):
            make_dng(path)
        else:
            _jpeg(path)
        ids.append(await _add(session, path))
    refused = await client.post("/api/catalog/images/join-pair", json={"image_ids": ids})
    assert refused.status_code == 422 and reason in refused.json()["detail"]
    assert len(await _entries(session)) == 2
