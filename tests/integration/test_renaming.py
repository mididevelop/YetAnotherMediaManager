"""Renaming catalog files to one scheme with a preview (``/api/rename``, spec: umbenennen)."""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogRename, CatalogRenameRun
from yamm.apps.thumbnail_viewer.renaming import FolderImage, RenameOptions, plan_folder
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.files import RENAME_PREFIX, is_media
from yamm.shared.jobs import JobStatus

from .catalog_data import clear_catalog

MD5 = "475c2ec5ff3ae467a50087b475426388"
IMAGES = ("Ciri 10.JPG", "lara_croft_276295.jpg", "lara_croft_311811.jpg", "c.jpg", "Foo.jpg")


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncGenerator[AsyncSession]:
        async with AsyncSession(
            bind=session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        ) as s:
            yield s

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    """``pile`` with five images, a hash-only one, sidecars and a file outside the catalog."""
    await clear_catalog(session)
    await session.execute(delete(CatalogRenameRun))
    root = tmp_path / "media"
    pile = root / "pile"
    pile.mkdir(parents=True)
    for name in (*IMAGES, f"{MD5}.jpg"):
        Image.new("RGB", (20, 10), "blue").save(pile / name, format="JPEG")
    (pile / "Ciri 10.JPG.xmp").write_text("<x/>")
    (pile / "Foo.json").write_text('{"prompt": "foo"}')
    (pile / "lara_croft-001.txt").write_text("not in the catalog")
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
        await c.post("/api/catalog/import/folder", json={"folder": str(pile)})
        await app.state.yamm.jobs.wait_idle()
        yield c
    await app.state.yamm.jobs.wait_idle()


async def _preview(client: httpx2.AsyncClient, **body: Any) -> dict[str, Any]:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    response = await client.post(
        "/api/rename/preview", json={"dir": str(pile), "only": "all", **body}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _run(client: httpx2.AsyncClient, url: str, body: dict[str, Any] | None = None) -> Any:
    started = await client.post(url, json=body)
    assert started.status_code == 202, started.text
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    job = (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()
    assert job["status"] == JobStatus.DONE, job
    return job["result"]


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


async def test_preview_rename_search_and_revert(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    before = _names(pile)
    shown = await _preview(client)
    new = {r["old"]: r["new"] for r in shown["rows"]}
    assert new == {
        "Ciri 10.JPG": "ciri_10.jpg",
        "lara_croft_276295.jpg": "lara_croft-002.jpg",  # -001 is taken by a text file
        "lara_croft_311811.jpg": "lara_croft-003.jpg",
        "c.jpg": "c.jpg",
        "Foo.jpg": "foo.jpg",
        f"{MD5}.jpg": "pile.jpg",  # nothing left: the folder's name
    }
    reasons = {r["old"]: r["reasons"] for r in shown["rows"]}
    assert "number" in reasons["lara_croft_276295.jpg"]
    assert reasons["c.jpg"] == []
    counts = shown["counts"]
    assert (counts["images"], counts["changes"], counts["unchanged"], counts["problems"]) == (
        6,
        5,
        1,
        0,
    )
    assert counts["files"] == 7  # with Ciri's XMP and Foo's prompt
    assert _names(pile) == before  # the preview changes nothing

    result = await _run(client, "/api/rename", {"dir": str(pile)})
    assert (result["images"], result["files"], result["failed"]) == (5, 7, [])
    assert _names(pile) == [
        "c.jpg",
        "ciri_10.jpg",
        "ciri_10.jpg.xmp",
        "foo.jpg",
        "foo.json",
        "lara_croft-001.txt",
        "lara_croft-002.jpg",
        "lara_croft-003.jpg",
        "pile.jpg",
    ]
    session.expire_all()
    paths = set(await session.scalars(select(CatalogImage.path)))
    kept = ("c.jpg", "ciri_10.jpg", "foo.jpg", "lara_croft-002.jpg", "lara_croft-003.jpg")
    assert paths == {str(pile / n) for n in (*kept, "pile.jpg")}
    prompt = await session.scalar(select(Prompt))
    assert prompt is not None and prompt.source_path == str(pile / "foo.json")

    # the old name stays findable and is shown
    page = (await client.get("/api/catalog/images", params={"filename": "276295"})).json()
    assert [(i["filename"], i["old_name"]) for i in page["images"]] == [
        ("lara_croft-002.jpg", "lara_croft_276295.jpg")
    ]
    # a second run changes nothing
    again = await _preview(client)
    assert again["counts"]["changes"] == 0

    runs = (await client.get("/api/rename/runs")).json()
    assert [(r["label"], r["images"], r["files"]) for r in runs] == [(str(pile), 5, 7)]
    result = await _run(client, f"/api/rename/runs/{runs[0]['id']}/revert")
    assert (result["restored"], result["skipped"]) == (7, [])
    assert _names(pile) == before
    session.expire_all()
    prompt = await session.scalar(select(Prompt))
    assert prompt is not None and prompt.source_path == str(pile / "Foo.json")
    assert not list(await session.scalars(select(CatalogRename)))
    response = await client.post(f"/api/rename/runs/{runs[0]['id']}/revert")
    assert response.status_code == 409


async def test_excluded_names_given_by_hand_and_selection(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    ids = {i.filename: i.id for i in await session.scalars(select(CatalogImage))}
    shown = await _preview(
        client,
        exclude=[ids["Foo.jpg"]],
        overrides={str(ids["Ciri 10.JPG"]): "Ciri am See"},
        drop_post_ids=False,
    )
    rows = {r["old"]: r for r in shown["rows"]}
    assert rows["Foo.jpg"]["excluded"] and rows["Foo.jpg"]["new"] == "Foo.jpg"
    assert rows["Ciri 10.JPG"]["new"] == "Ciri am See.jpg"
    assert rows["lara_croft_276295.jpg"]["new"] == "lara_croft_276295.jpg"
    bad = await _preview(client, overrides={str(ids["c.jpg"]): "../x"})
    assert {r["old"]: r["problem"] for r in bad["rows"]}["c.jpg"] == "invalid"

    # a selection renames only its images; the others count as taken
    response = await client.post(
        "/api/rename/preview", json={"image_ids": [ids["lara_croft_311811.jpg"]], "only": "all"}
    )
    assert [(r["old"], r["new"]) for r in response.json()["rows"]] == [
        ("lara_croft_311811.jpg", "lara_croft.jpg")
    ]
    result = await _run(client, "/api/rename", {"image_ids": [ids["lara_croft_311811.jpg"]]})
    assert result["files"] == 1
    assert (pile / "lara_croft.jpg").is_file()


async def test_a_refused_folder_is_renamed_back(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    before = _names(pile)
    # a catalog image (its file gone) holds one of the new paths: the catalog refuses
    taken = str(pile / "ciri_10.jpg")
    session.add(
        CatalogImage(
            path=taken, source_path=taken, folder=str(pile), filename="ciri_10.jpg", missing=True
        )
    )
    await session.flush()
    result = await _run(client, "/api/rename", {"dir": str(pile)})
    assert result["files"] == 0 and len(result["failed"]) == 1
    assert _names(pile) == before
    assert not list(await session.scalars(select(CatalogRenameRun)))


async def test_refused_with_file_protection(client: httpx2.AsyncClient) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, protect_files=True)
    for url in ("/api/rename/preview", "/api/rename"):
        response = await client.post(url, json={"dir": str(pile)})
        assert response.status_code == 403
    state.context.catalog = replace(state.catalog, protect_files=False)
    for body, code in [({}, 422), ({"dir": "/etc"}, 403), ({"dir": str(pile / "x")}, 404)]:
        response = await client.post("/api/rename/preview", json=body)
        assert response.status_code == code, (body, response.text)


def test_temporary_names_are_no_media() -> None:
    """Imports and the folder watch skip a file parked on a temporary name."""
    assert is_media(Path("a.jpg"))
    assert not is_media(Path(f"{RENAME_PREFIX}3-a.jpg"))


def test_variants_keep_one_stem_and_their_own_suffix(tmp_path: Path) -> None:
    """``a.jpg`` keeps its suffix, ``a.jpeg`` beside it keeps ``jpeg`` (no clash)."""
    for name in ("Hulk 956829.jpeg", "Hulk 956829.jpg", "Hulk 956829.json"):
        (tmp_path / name).write_bytes(b"x")
    images = [
        FolderImage(1, tmp_path / "Hulk 956829.jpeg", None, False, False, True),
        FolderImage(2, tmp_path / "Hulk 956829.jpg", None, False, False, True),
    ]
    plan = plan_folder(tmp_path, images, RenameOptions(), [], {})
    assert {r.old: (r.new, r.problem) for r in plan.rows} == {
        "Hulk 956829.jpeg": ("hulk.jpeg", None),
        "Hulk 956829.jpg": ("hulk.jpg", None),
    }
    assert sorted(new.name for _, new in plan.steps) == ["hulk.jpeg", "hulk.jpg", "hulk.json"]


def test_numbers_only_take_the_folder_name_in_their_old_order(tmp_path: Path) -> None:
    """Pages named by numbers share the folder's name (no tags); dates stay (§ 3.4)."""
    folder = tmp_path / "Issue 1 - The Beginning"
    folder.mkdir()
    names = ["10.jpg", "2.jpg", "1.jpg", "p3_cover.jpg", "2022-03-14 (2).jpg", "2022-03-14 (1).jpg"]
    for name in names:
        (folder / name).write_bytes(b"x")
    images = [FolderImage(i, folder / n, None, False, False, True) for i, n in enumerate(names, 1)]
    # the pages have different tags: they would split the pages into groups
    tags = {1: ["ciri"], 2: ["ciri", "geralt"], 3: ["yennefer"]}
    plan = plan_folder(folder, images, RenameOptions(), [], tags)
    assert {r.old: r.new for r in plan.rows} == {
        "1.jpg": "issue_1_the_beginning-001.jpg",
        "2.jpg": "issue_1_the_beginning-002.jpg",
        "10.jpg": "issue_1_the_beginning-003.jpg",
        "p3_cover.jpg": "p3_cover.jpg",
        "2022-03-14 (1).jpg": "2022_03_14-001.jpg",
        "2022-03-14 (2).jpg": "2022_03_14-002.jpg",
    }
    assert "folder" in next(r for r in plan.rows if r.old == "1.jpg").reasons

    # a second run changes nothing (§ 3.7)
    for row in plan.rows:
        (folder / row.old).rename(folder / row.new)
    again = [FolderImage(r.image_id, folder / r.new, None, False, False, True) for r in plan.rows]
    assert all(r.new == r.old for r in plan_folder(folder, again, RenameOptions(), [], tags).rows)
