"""Hotfolder: archives and images of a watched ``hotfolder`` go into the numbered folders."""

import io
import json
import os
import time
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.hotfolder import HotfolderError, classify, process
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings
from yamm.shared.jobs import JobStatus

from .catalog_data import clear_catalog


def _jpeg() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (20, 10), "green").save(data, "JPEG")
    return data.getvalue()


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    """Write a zip last changed an hour ago (settled for the watch)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    then = time.time() - 3600
    os.utime(path, (then, then))
    return path


def _tornado(path: Path, *times: str) -> Path:
    members = {}
    for t in times:
        members[f"Tornado_Img(1)/img/.jpeg/{t}.jpeg"] = _jpeg()
        members[f"Tornado_Img(1)/img/.png/{t}.png"] = b"png"
        members[f"Tornado_Img(1)/mdata/.json/{t}.json"] = json.dumps({"prompt": t}).encode()
        members[f"Tornado_Img(1)/mdata/.txt/{t}.txt"] = b"txt"
    return _zip(path, members)


def _gallery(path: Path, *names: str) -> Path:
    members = {"galleries/": b"", "galleries/general/": b""}
    for n in names:
        members[f"galleries/general/{n}.jpeg"] = _jpeg()
        members[f"galleries/general/{n}.info.json"] = json.dumps({"prompt": n}).encode()
    return _zip(path, members)


def _image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_jpeg())
    return path


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_classify_the_archive_kinds(tmp_path: Path) -> None:
    zipped = _tornado(tmp_path / "Tornado_Img(1) (1).zip", "2026-07-09T14-06-47", "2026-07-09T15")
    tornado = classify(zipped)
    assert tornado.kind == "tornado" and tornado.done_name == "Tornado_2026-07-09T14-06-47.zip"
    assert sorted(name for _, name in tornado.members) == [
        "2026-07-09T14-06-47.jpeg",
        "2026-07-09T14-06-47.json",
        "2026-07-09T15.jpeg",
        "2026-07-09T15.json",
    ]
    gallery = classify(_gallery(tmp_path / "media_gallery_backup_x.zip", "abc"))
    assert gallery.kind == "gallery" and gallery.done_name == "media_gallery_backup_x.zip"
    assert sorted(name for _, name in gallery.members) == ["abc.info.json", "abc.jpeg"]
    flat = {"a.jpeg": _jpeg(), "a.json": b"{}", "x.txt": b""}
    plain = classify(_zip(tmp_path / "plain.zip", flat))
    assert plain.kind == "plain"
    assert sorted(name for _, name in plain.members) == ["a.jpeg", "a.json"]
    with pytest.raises(HotfolderError, match="no images"):
        classify(_zip(tmp_path / "other.zip", {"docs/readme.txt": b""}))


def test_process_fills_the_last_folder_then_counts_on(tmp_path: Path) -> None:
    _image(tmp_path / "01_general" / "old.jpeg")
    _image(tmp_path / "02_general" / "b.jpeg")
    _image(tmp_path / "02_general" / "dup.jpeg")
    hot = tmp_path / "hotfolder"
    _tornado(hot / "Tornado_Img(1).zip", "t1", "t2")
    _gallery(hot / "media_gallery_backup_1.zip", "g1", "dup")
    _zip(hot / "broken.zip", {"docs/readme.txt": b""})
    _image(hot / "loose.jpeg")
    (hot / "loose.json").write_text("{}")

    report = process(hot, limit=3, settle=-10)
    assert report.archives == ["media_gallery_backup_1.zip", "Tornado_Img(1).zip"]
    assert report.duplicates == 1 and report.images == 4
    assert [e.split(":")[0] for e in report.errors] == ["broken.zip"]
    # 02_general (2 images) takes one more, then 03_general is opened for the rest
    assert _names(tmp_path / "02_general") == ["b.jpeg", "dup.jpeg", "g1.info.json", "g1.jpeg"]
    assert _names(tmp_path / "03_general") == [
        "loose.jpeg",
        "loose.json",
        "t1.jpeg",
        "t1.json",
        "t2.jpeg",
        "t2.json",
    ]
    assert _names(hot) == ["_importiert", "broken.zip"]
    assert _names(hot / "_importiert") == ["Tornado_t1.zip", "media_gallery_backup_1.zip"]
    assert [new.parent.name for _, new in report.moved] == ["03_general", "03_general"]


def test_process_needs_numbered_folders(tmp_path: Path) -> None:
    _image(tmp_path / "hotfolder" / "a.jpeg")
    with pytest.raises(HotfolderError, match="no numbered folders"):
        process(tmp_path / "hotfolder", limit=3, settle=-10)


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            bind=session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as s:
            yield s

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _image(root / "to_upscale" / "01_general" / "a.jpeg")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=root / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    state = app.state.yamm
    state.session_factory = _factory(session)
    state.context.catalog = replace(state.catalog, hotfolder=True, folder_limit=2)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = state  # type: ignore[attr-defined]
        yield c
    await state.jobs.wait_idle()


async def test_watched_hotfolder_unpacks_sorts_and_imports(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    up: Path = client.root / "to_upscale"  # type: ignore[attr-defined]
    hot = up / "hotfolder"
    _tornado(hot / "Tornado_Img(3).zip", "2026-07-09T14-06-47", "2026-07-09T14-07-00")
    added = await client.post("/api/catalog/watch", json={"folder": str(hot), "recursive": False})
    assert added.status_code == 200, added.text
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    state = (await client.get("/api/catalog/watch")).json()
    assert state["folders"][0]["found"] == 1

    jobs = (await client.get("/api/catalog/jobs", params={"kind": "hotfolder"})).json()
    assert jobs[0]["status"] == JobStatus.DONE, jobs[0]
    assert jobs[0]["result"]["images"] == 2 and jobs[0]["result"]["archives"] == 1
    assert _names(hot / "_importiert") == ["Tornado_2026-07-09T14-06-47.zip"]
    # 01_general held one image: one more fits, the second goes into 02_general
    session.expire_all()
    paths = set(await session.scalars(select(CatalogImage.path)))
    assert paths == {
        str(up / "01_general" / "2026-07-09T14-06-47.jpeg"),
        str(up / "02_general" / "2026-07-09T14-07-00.jpeg"),
    }
    linked = await session.scalar(select(PromptImage.prompt_id).limit(1))
    prompt = await session.get(Prompt, linked)
    assert prompt is not None and prompt.source_path.endswith(".json")


async def test_hotfolder_only_with_the_catalog_option(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, hotfolder=False)
    up: Path = client.root / "to_upscale"  # type: ignore[attr-defined]
    _tornado(up / "hotfolder" / "Tornado_Img(4).zip", "t")
    await client.post("/api/catalog/watch", json={"folder": str(up / "hotfolder")})
    await state.jobs.wait_idle()
    assert (up / "hotfolder" / "Tornado_Img(4).zip").is_file()
    assert (await client.get("/api/catalog/jobs", params={"kind": "hotfolder"})).json() == []


async def test_no_hotfolder_in_a_photo_catalog(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, kind=CatalogKind.PHOTO)
    assert state.catalog.hotfolder and not state.catalog.uses_hotfolder
    up: Path = client.root / "to_upscale"  # type: ignore[attr-defined]
    _tornado(up / "hotfolder" / "Tornado_Img(5).zip", "t")
    loose = _image(up / "hotfolder" / "loose.jpeg")
    os.utime(loose, (time.time() - 3600, time.time() - 3600))  # settled
    await client.post("/api/catalog/watch", json={"folder": str(up / "hotfolder")})
    await state.jobs.wait_idle()
    # imported like any watched folder: nothing unpacked, nothing sorted
    assert (up / "hotfolder" / "Tornado_Img(5).zip").is_file()
    assert (await client.get("/api/catalog/jobs", params={"kind": "hotfolder"})).json() == []
    imports = (await client.get("/api/catalog/jobs", params={"kind": "folder-import"})).json()
    assert imports and imports[0]["result"]["imported"] == 1, imports
