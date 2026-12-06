"""File manager of the folder view: create, rename and move folders and image files."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogWatchFolder
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.jobs import JobStatus

from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    """Sessions on the test's connection whose commit and rollback stay in a savepoint."""

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            bind=session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as s:
            yield s

    return factory


def _jpeg(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 10), "blue").save(path)
    return path


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    """Media root with ``daten/A/a.jpg`` (+ XMP), ``daten/B/b.jpg``, both in the catalog."""
    await clear_catalog(session)
    root = tmp_path / "media"
    _jpeg(root / "daten" / "A" / "a.jpg")
    (root / "daten" / "A" / "a.jpg.xmp").write_text("<x/>")
    _jpeg(root / "daten" / "B" / "b.jpg")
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
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        await c.post("/api/catalog/import/folder", json={"folder": str(root / "daten")})
        await app.state.yamm.jobs.wait_idle()
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _paths(session: AsyncSession) -> set[str]:
    return set(await session.scalars(select(CatalogImage.path)))


async def _move(client: httpx2.AsyncClient, body: dict) -> dict:
    started = await client.post("/api/files/move", json=body)
    assert started.status_code == 202, started.text
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    job = (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()
    assert job["status"] == JobStatus.DONE, job
    return job


async def test_new_folder_and_move_folders_into_it(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    data: Path = client.root / "daten"  # type: ignore[attr-defined]
    created = await client.post("/api/files/folder", json={"parent": str(data), "name": "AI"})
    assert created.status_code == 201, created.text
    ai = Path(created.json()["path"])
    assert ai == data / "AI" and ai.is_dir()
    again = await client.post("/api/files/folder", json={"parent": str(data), "name": "AI"})
    assert again.status_code == 409

    body = {"sources": [str(data / "A"), str(data / "B")], "target": str(ai)}
    shown = (await client.post("/api/files/move/preview", json=body)).json()
    assert [(m["target"], m["images"]) for m in shown["moves"]] == [
        (str(ai / "A"), 1),
        (str(ai / "B"), 1),
    ]
    assert (data / "A").is_dir()  # the preview moves nothing

    job = await _move(client, body)
    assert job["result"]["done"] == 2 and job["result"]["images"] == 2
    assert sorted(p.name for p in data.iterdir()) == ["AI"]
    session.expire_all()
    assert await _paths(session) == {str(ai / "A" / "a.jpg"), str(ai / "B" / "b.jpg")}


async def test_rename_a_folder_and_move_an_image(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    data: Path = client.root / "daten"  # type: ignore[attr-defined]
    await _move(client, {"sources": [str(data / "B")], "name": "Bilder"})
    assert (data / "Bilder" / "b.jpg").is_file()

    body = {"sources": [str(data / "A" / "a.jpg")], "target": str(data / "Bilder")}
    (shown,) = (await client.post("/api/files/move/preview", json=body)).json()["moves"]
    assert shown["file"] and shown["sidecars"] == ["a.jpg.xmp"]
    job = await _move(client, body)
    assert job["result"]["sidecars"] == 1
    assert sorted(p.name for p in (data / "Bilder").iterdir()) == ["a.jpg", "a.jpg.xmp", "b.jpg"]
    session.expire_all()
    assert await _paths(session) == {str(data / "Bilder" / n) for n in ("a.jpg", "b.jpg")}


async def test_refused(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    data = root / "daten"
    (root / "trash").mkdir()
    for body, code in [
        ({"sources": [str(data / "A")], "name": "B"}, 409),  # taken
        ({"sources": [str(data / "A")], "name": "x/y"}, 422),
        ({"sources": [str(data / "A")], "target": str(data / "A" / "inner")}, 404),
        ({"sources": [str(data / "A")], "target": str(data / "A")}, 409),  # into itself
        ({"sources": [str(data / "A" / "a.jpg")], "name": "c.jpg"}, 422),
        ({"sources": [str(root)], "target": str(data)}, 422),  # a media root
        ({"sources": [str(data / "A")], "target": str(root / "trash")}, 422),
        ({"sources": [str(data / "A")], "target": "/etc"}, 403),
        ({"sources": [str(data / "nope")], "target": str(data / "B")}, 404),
        ({"sources": [str(data / "A")]}, 422),
    ]:
        response = await client.post("/api/files/move", json=body)
        assert response.status_code == code, (body, response.text)
    bad = await client.post("/api/files/folder", json={"parent": str(data), "name": ".."})
    assert bad.status_code == 422
    outside = await client.post("/api/files/folder", json={"parent": "/tmp", "name": "x"})
    assert outside.status_code == 403
    assert (data / "A" / "a.jpg").is_file()


async def test_file_protection_refuses(client: httpx2.AsyncClient) -> None:
    data: Path = client.root / "daten"  # type: ignore[attr-defined]
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, protect_files=True)
    response = await client.post("/api/files/folder", json={"parent": str(data), "name": "AI"})
    assert response.status_code == 403
    moved = await client.post("/api/files/move", json={"sources": [str(data / "A")], "name": "Z"})
    assert moved.status_code == 403


async def _delete_folder(client: httpx2.AsyncClient, folder: Path) -> dict:
    started = await client.post("/api/files/delete-folder", json={"folder": str(folder)})
    assert started.status_code == 202, started.text
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    return (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()


async def test_delete_a_folder_with_everything_in_it(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    folder = root / "daten" / "A"
    (folder / "notes.txt").write_text("not in the catalog")
    (folder / "sub").mkdir()
    (folder / "sub" / "x.txt").write_text("x")
    (folder / "leer").mkdir()
    session.add(CatalogWatchFolder(path=str(folder / "sub")))
    session.add(CatalogWatchFolder(path=str(root / "daten" / "B")))
    await session.execute(
        text(
            "INSERT INTO catalog_info (id, name, protect_files, variant_dirs)"
            " VALUES (1, 'T', false, :dirs)"
            " ON CONFLICT (id) DO UPDATE SET variant_dirs = EXCLUDED.variant_dirs"
        ),
        {"dirs": [str(folder / "sub"), str(root / "daten" / "B")]},
    )
    await session.flush()

    shown = await client.post("/api/files/delete-folder/preview", json={"folder": str(folder)})
    assert shown.status_code == 200, shown.text
    preview = shown.json()
    assert (preview["images"], preview["files"], preview["folders"]) == (1, 4, 2)
    assert folder.is_dir()  # the preview deletes nothing

    job = await _delete_folder(client, folder)
    assert job["status"] == JobStatus.DONE, job
    assert job["result"]["images"] == 1 and job["result"]["files"] == 4
    assert not folder.exists()
    (day,) = (root / "trash").iterdir()
    kept = day / folder.relative_to(folder.anchor)
    assert sorted(str(p.relative_to(kept)) for p in kept.rglob("*") if p.is_file()) == [
        "a.jpg",
        "a.jpg.xmp",
        "notes.txt",
        "sub/x.txt",
    ]
    session.expire_all()
    assert await _paths(session) == {str(root / "daten" / "B" / "b.jpg")}
    watched = set(await session.scalars(select(CatalogWatchFolder.path)))
    assert watched == {str(root / "daten" / "B")}
    variants = await session.scalar(text("SELECT variant_dirs FROM catalog_info WHERE id = 1"))
    assert variants == [str(root / "daten" / "B")]


async def test_delete_folder_refused(client: httpx2.AsyncClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    data = root / "daten"
    (root / "trash").mkdir()
    (data / "A" / "a.jpg.xmp").unlink()
    for folder, code in [
        (root, 422),  # a media root
        (root / "trash", 422),
        (data / "nope", 404),
        (data / "A" / "a.jpg", 422),  # no folder
        (Path("/etc"), 403),
    ]:
        for url in ("/api/files/delete-folder/preview", "/api/files/delete-folder"):
            response = await client.post(url, json={"folder": str(folder)})
            assert response.status_code == code, (folder, response.text)
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, protect_files=True)
    protected = await client.post("/api/files/delete-folder", json={"folder": str(data / "A")})
    assert protected.status_code == 403
    assert (data / "A" / "a.jpg").is_file()
