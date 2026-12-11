"""Remove images from the catalog or delete them with their XMP and prompt JSON sidecars."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import DtImage
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.removal import remove_images
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, render_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog, load_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _write_folder(folder: Path) -> None:
    folder.mkdir(parents=True)
    for name in ("a.jpg", "b.jpg", "c.jpg", "c.png", "d.jpg"):
        Image.new("RGB", (20, 10), "blue").save(folder / name)
    meta = {"date": 1766015762937, "w": 20, "h": 10}
    # a: own XMP and a prompt JSON named differently (linked by meta.id)
    (folder / "a.jpg.xmp").write_bytes(render_sidecar(XmpMetadata(rating=3)))
    (folder / "x.info.json").write_text(
        json.dumps({"meta": meta | {"id": "a"}, "info": {"prompt": "a fox"}})
    )
    # b: Adobe-style XMP and a Tornado JSON named after the stem
    (folder / "b.xmp").write_bytes(render_sidecar(XmpMetadata(rating=1)))
    (folder / "b.json").write_text(json.dumps({"filename": "b.jpg", "prompt": "a lake"}))
    # c.jpg and c.png share one prompt JSON
    (folder / "c.info.json").write_text(
        json.dumps({"meta": meta | {"id": "c"}, "info": {"prompt": "a tree"}})
    )


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _write_folder(root / "gen")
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
        c.app = app  # type: ignore[attr-defined]
        await _import(c)
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _import(client: httpx2.AsyncClient) -> None:
    folder = str(client.root / "gen")  # type: ignore[attr-defined]
    job = (await client.post("/api/catalog/import/folder", json={"folder": folder})).json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return
        await asyncio.sleep(0.02)
    raise AssertionError("import did not finish")


async def _ids(client: httpx2.AsyncClient) -> dict[str, int]:
    page = (await client.get("/api/catalog/images", params={"missing": "show"})).json()
    return {i["filename"]: i["id"] for i in page["images"]}


def _trashed(trash: Path, original: Path) -> Path:
    day = datetime.now().strftime("%Y-%m-%d")
    return trash / day / original.relative_to(original.anchor)


async def test_delete_moves_image_xmp_and_prompt_json(
    client: httpx2.AsyncClient, session: AsyncSession, tmp_path: Path
) -> None:
    folder = client.root / "gen"  # type: ignore[attr-defined]
    ids = await _ids(client)
    # the preview lists exactly what will move, without changing anything
    preview = await client.post(
        "/api/catalog/images/delete/preview", json={"image_ids": [ids["a.jpg"]]}
    )
    assert preview.json() == {
        "images": 1,
        "files": [str(folder / n) for n in ("a.jpg", "a.jpg.xmp", "x.info.json")],
        "missing": [],
        "originals": 0,
    }
    assert (folder / "a.jpg").exists()
    response = await client.post("/api/catalog/images/delete", json={"image_ids": [ids["a.jpg"]]})
    result = response.json()
    assert (result["images"], result["prompts"], result["failed"]) == (1, 1, {})
    assert result["trash_dir"] == str(tmp_path / "trash")
    for name in ("a.jpg", "a.jpg.xmp", "x.info.json"):
        assert not (folder / name).exists()
        assert _trashed(tmp_path / "trash", folder / name).is_file()
        assert result["moved"][str(folder / name)] == str(
            _trashed(tmp_path / "trash", folder / name)
        )
    assert "a.jpg" not in await _ids(client)
    sources = set(await session.scalars(select(Prompt.source_path)))
    assert str(folder / "x.info.json") not in sources

    # the same name deleted again the same day goes into a second folder
    Image.new("RGB", (5, 5)).save(folder / "a.jpg")
    await _import(client)
    again = (await _ids(client))["a.jpg"]
    result = (await client.post("/api/catalog/images/delete", json={"image_ids": [again]})).json()
    assert result["moved"][str(folder / "a.jpg")].endswith(
        f"{datetime.now():%Y-%m-%d}_2{folder / 'a.jpg'}"
    )


async def test_shared_prompt_json_and_stem_sidecars_stay_with_the_other_image(
    client: httpx2.AsyncClient,
) -> None:
    folder = client.root / "gen"  # type: ignore[attr-defined]
    ids = await _ids(client)
    result = (
        await client.post("/api/catalog/images/delete", json={"image_ids": [ids["c.jpg"]]})
    ).json()
    assert list(result["moved"]) == [str(folder / "c.jpg")]
    assert (folder / "c.info.json").is_file()  # still describes c.png
    page = (await client.get("/api/catalog/images")).json()
    assert {i["filename"]: i["prompt_id"] is not None for i in page["images"]}["c.png"]

    # deleting the last image of the prompt takes the JSON along
    result = (
        await client.post("/api/catalog/images/delete", json={"image_ids": [ids["c.png"]]})
    ).json()
    assert set(result["moved"]) == {str(folder / "c.png"), str(folder / "c.info.json")}


async def test_every_prompt_json_of_the_image_goes_along(
    client: httpx2.AsyncClient,
) -> None:
    folder = client.root / "gen"  # type: ignore[attr-defined]
    meta = {"date": 1766015762937, "w": 20, "h": 10}
    # a second sidecar for a (not linked: a has x.info.json) and one in other case
    (folder / "y.info.json").write_text(
        json.dumps({"meta": meta | {"id": "a"}, "info": {"prompt": "a fox again"}})
    )
    Image.new("RGB", (20, 10), "blue").save(folder / "F.jpg")
    (folder / "f.INFO.json").write_text("{not even json")
    # an export set: the JSON lies in mdata/.json, unreadable for the prompt import
    images = client.root / "set" / "img"  # type: ignore[attr-defined]
    meta_dir = client.root / "set" / "mdata" / ".json"  # type: ignore[attr-defined]
    images.mkdir(parents=True)
    meta_dir.mkdir(parents=True)
    for name in ("s.jpg", "t.jpg"):
        Image.new("RGB", (20, 10), "red").save(images / name)
    (meta_dir / "s.json").write_text("{broken")
    (meta_dir / "t.json").write_text("{broken")
    (images / ".png").mkdir()
    Image.new("RGB", (20, 10), "red").save(images / ".png" / "t.png")  # t's variant stays
    await _import(client)
    job = (await client.post("/api/catalog/import/folder", json={"folder": str(images)})).json()
    for _ in range(500):
        if (await client.get(f"/api/catalog/jobs/{job['id']}")).json()["status"] == "done":
            break
        await asyncio.sleep(0.02)
    ids = await _ids(client)

    body = {"image_ids": [ids["a.jpg"], ids["F.jpg"], ids["s.jpg"], ids["t.jpg"]]}
    result = (await client.post("/api/catalog/images/delete", json=body)).json()
    assert set(result["moved"]) == {
        str(folder / n) for n in ("a.jpg", "a.jpg.xmp", "x.info.json", "y.info.json")
    } | {str(folder / "F.jpg"), str(folder / "f.INFO.json")} | {
        str(images / "s.jpg"), str(meta_dir / "s.json"), str(images / "t.jpg")
    }  # fmt: skip
    assert result["prompts"] == 2
    assert (meta_dir / "t.json").is_file()


async def test_delete_an_image_whose_file_is_already_gone(client: httpx2.AsyncClient) -> None:
    folder = client.root / "gen"  # type: ignore[attr-defined]
    (folder / "b.jpg").unlink()
    ids = await _ids(client)
    body = {"image_ids": [ids["b.jpg"]]}
    preview = (await client.post("/api/catalog/images/delete/preview", json=body)).json()
    assert preview["missing"] == [str(folder / "b.jpg")] and len(preview["files"]) == 2
    result = (
        await client.post("/api/catalog/images/delete", json={"image_ids": [ids["b.jpg"]]})
    ).json()
    assert result["images"] == 1
    assert set(result["moved"]) == {str(folder / "b.xmp"), str(folder / "b.json")}


async def test_failed_move_keeps_the_image(client: httpx2.AsyncClient, tmp_path: Path) -> None:
    (tmp_path / "trash").write_text("not a folder")
    ids = await _ids(client)
    result = (
        await client.post("/api/catalog/images/delete", json={"image_ids": [ids["d.jpg"]]})
    ).json()
    assert result["images"] == 0 and list(result["failed"]) == [
        str(client.root / "gen" / "d.jpg")  # type: ignore[attr-defined]
    ]
    assert "d.jpg" in await _ids(client)


async def test_remove_keeps_files_and_a_folder_import_adds_them_again(
    client: httpx2.AsyncClient,
) -> None:
    folder = client.root / "gen"  # type: ignore[attr-defined]
    ids = await _ids(client)
    response = await client.post(
        "/api/catalog/images/remove", json={"image_ids": [ids["a.jpg"], ids["d.jpg"]]}
    )
    assert response.json() == {"removed": 2}
    assert {"a.jpg", "d.jpg"}.isdisjoint(await _ids(client))
    assert (folder / "a.jpg").is_file() and (folder / "x.info.json").is_file()
    await _import(client)
    assert {"a.jpg", "d.jpg"} <= set(await _ids(client))
    assert (
        await client.post("/api/catalog/images/remove", json={"image_ids": []})
    ).status_code == 422


async def test_remove_folder_with_sub_folders_keeps_files_and_stops_watching(
    client: httpx2.AsyncClient,
) -> None:
    root = client.root  # type: ignore[attr-defined]
    folder = root / "gen"
    jobs = client.app.state.yamm.jobs  # type: ignore[attr-defined]
    for image in (folder / "sub" / "e.jpg", root / "gen2" / "f.jpg"):
        image.parent.mkdir()
        Image.new("RGB", (20, 10), "red").save(image)
    await _import(client)
    await client.post("/api/catalog/import/folder", json={"folder": str(root / "gen2")})
    await jobs.wait_idle()
    assert (await client.post("/api/catalog/watch", json={"folder": str(folder)})).is_success
    await jobs.wait_idle()
    before = await _ids(client)
    assert {"e.jpg", "f.jpg"} <= set(before)

    body = {"folder": f"{folder}/"}
    plan = (await client.post("/api/catalog/folder/remove/preview", json=body)).json()
    assert plan == {"folder": str(folder), "images": len(before) - 1, "watches": 1}
    assert set(await _ids(client)) == set(before)  # the preview changes nothing

    done = (await client.post("/api/catalog/folder/remove", json=body)).json()
    assert done == plan
    assert set(await _ids(client)) == {"f.jpg"}  # gen2 only shares the name prefix
    assert (folder / "a.jpg").is_file() and (folder / "sub" / "e.jpg").is_file()
    assert (await client.get("/api/catalog/watch")).json()["folders"] == []
    for bad in ("/", "gen", "/a/../b"):
        response = await client.post("/api/catalog/folder/remove", json={"folder": bad})
        assert response.status_code == 422, bad


async def test_removed_darktable_images_do_not_come_back(session: AsyncSession) -> None:
    def image(dt_id: int) -> DtImage:
        path = Path(f"/photos/{dt_id}.jpg")
        return DtImage(
            id=dt_id,
            film_id=1,
            filename=path.name,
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
        )

    data = DarktableData([image(1), image(2)], [], [])
    await load_catalog(session, data)
    removed = await session.scalar(select(CatalogImage.id).where(CatalogImage.darktable_id == 1))
    assert removed is not None
    assert (await remove_images(session, [removed])).image_ids == [removed]
    report = await import_darktable(session, DarktableData([image(1), image(2), image(3)], [], []))
    assert (report.images, report.existing_images, report.removed) == (1, 1, 1)
    ids = set(await session.scalars(select(CatalogImage.darktable_id)))
    assert ids == {2, 3}
    assert await session.scalar(select(func.count()).select_from(CatalogImage)) == 2
