"""Splitting numbered folders at a limit, compacted from the back (``/api/files/split``)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.relocate import RelocateError, relocate_files
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.splitting import SplitError, groups_of, plan_split
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings
from yamm.shared.jobs import JobStatus

from .catalog_data import clear_catalog


def _files(folder: Path, *names: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"x")


def _counts(plan) -> dict[str, tuple[int, int]]:  # noqa: ANN001
    return {s.path.name: (s.before, s.count) for s in plan.slots}


def test_groups_keep_variants_upscales_and_sidecars_together(tmp_path: Path) -> None:
    _files(tmp_path, "a.jpg", "a.png", "a_x2.jpg", "a.json", "a.jpg.xmp", "b.jpg", "orphan.json")
    groups, others = groups_of(tmp_path)
    assert [(g.key, len(g.images)) for g in groups] == [("a", 3), ("b", 1)]
    assert sorted(p.name for p in groups[0].sidecars) == ["a.jpg.xmp", "a.json"]
    assert others == 1


def test_overflow_fills_gaps_then_the_back_empties(tmp_path: Path) -> None:
    _files(tmp_path / "01_g", *(f"a{i}.jpg" for i in range(5)))  # 2 too many
    _files(tmp_path / "02_g", "b0.jpg")
    _files(tmp_path / "03_g")  # empty: filled too
    _files(tmp_path / "04_g", "d0.jpg", "d1.jpg")
    _files(tmp_path / "other")  # not numbered: ignored
    plan = plan_split(tmp_path, 3)
    assert plan.name == "g"
    assert _counts(plan) == {"01_g": (5, 3), "02_g": (1, 3), "03_g": (0, 2), "04_g": (2, 0)}
    # the first names stay, the overflow goes on in name order
    assert sorted(g.key for g in plan.slots[0].groups) == ["a0", "a1", "a2"]
    assert [s.path.name for s in plan.emptied] == ["04_g"]
    assert plan.images == 4


def test_new_folders_count_on_and_the_hotfolder_stays(tmp_path: Path) -> None:
    _files(tmp_path / "08_g", *(f"a{i}.jpg" for i in range(7)))
    _files(tmp_path / "09_g", "hot.jpg")
    plan = plan_split(tmp_path, 2, "neu", hotfolder=tmp_path / "09_g")
    assert _counts(plan) == {"08_g": (7, 2), "10_neu": (0, 2), "11_neu": (0, 2), "12_neu": (0, 1)}
    assert all(t.source == tmp_path / "08_g" for t in plan.transfers)
    with pytest.raises(SplitError, match="no numbered folder"):
        plan_split(tmp_path, 2, hotfolder=tmp_path / "x")
    with pytest.raises(SplitError, match="no numbered folders"):
        plan_split(tmp_path / "08_g", 2)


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
    """``pile/01_g`` with 3 images (one with a prompt), ``02_g`` with 1, all in the catalog."""
    await clear_catalog(session)
    root = tmp_path / "media"
    for rel in ("01_g/a.jpg", "01_g/b.jpg", "01_g/c.jpg", "02_g/d.jpg"):
        (root / "pile" / rel).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (20, 10), "blue").save(root / "pile" / rel)
    (root / "pile" / "01_g" / "c.json").write_text('{"prompt": "c"}')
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
    state = app.state.yamm
    state.context.catalog = replace(state.catalog, folder_split=True)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        await c.post("/api/catalog/import/folder", json={"folder": str(root / "pile")})
        await app.state.yamm.jobs.wait_idle()
        yield c
    await app.state.yamm.jobs.wait_idle()


async def test_split_moves_files_and_catalog_and_deletes_empty_folders(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    body = {"parent": str(pile), "limit": 2, "delete_empty": True}
    shown = (await client.post("/api/files/split/preview", json=body)).json()
    assert shown["name"] == "g" and shown["numbered"] == [str(pile / "01_g"), str(pile / "02_g")]
    assert [(f["path"], f["before"], f["after"]) for f in shown["folders"]] == [
        (str(pile / "01_g"), 3, 2),
        (str(pile / "02_g"), 1, 2),
    ]
    assert shown["images"] == 1  # c.jpg (with its prompt) goes to 02_g

    started = await client.post("/api/files/split", json=body)
    assert started.status_code == 202, started.text
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    job = (await client.get(f"/api/catalog/jobs/{started.json()['id']}")).json()
    assert job["status"] == JobStatus.DONE, job
    result = job["result"]
    assert (result["images"], result["catalog"], result["prompts"]) == (1, 1, 1)
    assert sorted(p.name for p in (pile / "02_g").iterdir()) == ["c.jpg", "c.json", "d.jpg"]

    session.expire_all()
    image = await session.scalar(select(CatalogImage).where(CatalogImage.filename == "c.jpg"))
    assert image is not None
    assert (image.path, image.folder, image.missing) == (
        str(pile / "02_g" / "c.jpg"),
        str(pile / "02_g"),
        False,
    )
    prompt = await session.scalar(select(Prompt))
    assert prompt is not None
    moved = pile / "02_g"
    assert (prompt.source_path, prompt.folder) == (str(moved / "c.json"), str(moved))

    # compacting into fewer folders empties the last one, which goes
    body = {"parent": str(pile), "limit": 4, "delete_empty": True}
    await client.post("/api/files/split", json=body)
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    assert [p.name for p in pile.iterdir()] == ["01_g"]
    assert len(list((pile / "01_g").glob("*.jpg"))) == 4


async def test_split_refused(client: httpx2.AsyncClient) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    for body, code in [
        ({"parent": str(pile / "01_g")}, 422),  # no numbered folders
        ({"parent": str(pile), "hotfolder": str(pile / "01_g" / "a.jpg")}, 422),
        ({"parent": str(pile), "name": "a/b"}, 422),
        ({"parent": str(pile), "limit": 0}, 422),
        ({"parent": "/etc"}, 403),
    ]:
        response = await client.post("/api/files/split/preview", json=body)
        assert response.status_code == code, (body, response.text)


async def test_split_is_an_option_of_the_catalog(client: httpx2.AsyncClient) -> None:
    pile: Path = client.root / "pile"  # type: ignore[attr-defined]
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, folder_split=False)
    for url in ("/api/files/split/preview", "/api/files/split"):
        response = await client.post(url, json={"parent": str(pile)})
        assert response.status_code == 403
        assert "does not split folders" in response.text
    state.context.catalog = replace(state.catalog, folder_split=True, protect_files=True)
    response = await client.post("/api/files/split/preview", json={"parent": str(pile)})
    assert response.status_code == 403
    # the option only counts where the catalog type offers splitting folders
    state.context.catalog = replace(state.catalog, protect_files=False, kind=CatalogKind.PHOTO)
    assert state.catalog.folder_split and not state.catalog.splits_folders
    response = await client.post("/api/files/split/preview", json={"parent": str(pile)})
    assert response.status_code == 403
    state.context.catalog = replace(state.catalog, kind=CatalogKind.GENERATIVE)
    response = await client.post("/api/files/split/preview", json={"parent": str(pile)})
    assert response.status_code == 200


async def test_relocate_files_refuses_a_taken_path(session: AsyncSession, tmp_path: Path) -> None:
    await clear_catalog(session)
    for name in ("a.jpg", "b.jpg"):
        path = tmp_path / name
        session.add(
            CatalogImage(path=str(path), source_path=str(path), folder=str(tmp_path), filename=name)
        )
    await session.flush()
    with pytest.raises(RelocateError, match="catalog image already"):
        await relocate_files(session, [(str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg"))])
