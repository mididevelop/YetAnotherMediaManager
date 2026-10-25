"""Moving folders and image files on disk with their catalog paths (``yamm-relocate --move``)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.models import (
    CatalogCollection,
    CatalogImage,
    CatalogRemovedFile,
    CatalogWatchFolder,
)
from yamm.apps.thumbnail_viewer.moving import MoveError, plan_moves, preview, run_moves
from yamm.apps.thumbnail_viewer.relocate import RelocateError

from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def _image(path: Path) -> CatalogImage:
    return CatalogImage(
        path=str(path), source_path=str(path), folder=str(path.parent), filename=path.name
    )


def _prompt(path: Path, key: str) -> Prompt:
    return Prompt(
        source_path=str(path),
        folder=str(path.parent),
        key=key,
        format="tornado",
        content_hash=key,
        core=key,
        effective=key,
        effective_hash=key,
        raw={},
    )


@pytest.fixture
async def catalog(session: AsyncSession, tmp_path: Path) -> AsyncSession:
    """``daten/A`` (image with XMP and prompt), ``daten/B/sub`` and an empty ``daten/AI``."""
    await clear_catalog(session)
    for table in (CatalogCollection, CatalogRemovedFile, CatalogWatchFolder):
        for row in await session.scalars(select(table)):
            await session.delete(row)
    data = tmp_path / "daten"
    a = _file(data / "A" / "a.jpg")
    _file(data / "A" / "a.jpg.xmp")
    prompt_file = _file(data / "A" / "a.json")
    b = _file(data / "B" / "sub" / "b.jpg")
    (data / "AI").mkdir()
    image_a, image_b = _image(a), _image(b)
    prompt = _prompt(prompt_file, "a")
    session.add_all([image_a, image_b, prompt])
    await session.flush()
    session.add(PromptImage(image_id=image_a.id, prompt_id=prompt.id))
    session.add(CatalogWatchFolder(path=str(data / "B")))
    session.add(CatalogRemovedFile(path=str(data / "A" / "gone.jpg")))
    session.add(CatalogCollection(name="A", filter={"folder": str(data / "A")}))
    await session.flush()
    session.info["data"] = data
    return session


async def _paths(session: AsyncSession) -> dict[str, tuple[str, str, bool]]:
    rows = await session.execute(
        select(CatalogImage.filename, CatalogImage.path, CatalogImage.folder, CatalogImage.missing)
    )
    return {name: (path, folder, missing) for name, path, folder, missing in rows}


async def test_move_folders_into_a_new_one(catalog: AsyncSession) -> None:
    data: Path = catalog.info["data"]
    ai = data / "AI"
    moves = plan_moves([data / "A", data / "B"], ai)
    assert [m.target for m in moves] == [ai / "A", ai / "B"]
    reports = await run_moves(_factory(catalog), moves)
    assert [r.images for r in reports] == [1, 1]

    assert sorted(p.name for p in data.iterdir()) == ["AI"]
    assert (ai / "A" / "a.jpg.xmp").is_file() and (ai / "B" / "sub" / "b.jpg").is_file()
    assert await _paths(catalog) == {
        "a.jpg": (str(ai / "A" / "a.jpg"), str(ai / "A"), False),
        "b.jpg": (str(ai / "B" / "sub" / "b.jpg"), str(ai / "B" / "sub"), False),
    }
    prompt = await catalog.scalar(select(Prompt))
    assert prompt is not None and prompt.source_path == str(ai / "A" / "a.json")
    assert await catalog.scalar(select(CatalogWatchFolder.path)) == str(ai / "B")
    assert await catalog.scalar(select(CatalogRemovedFile.path)) == str(ai / "A" / "gone.jpg")
    collection = await catalog.scalar(select(CatalogCollection))
    assert collection is not None and collection.filter["folder"] == str(ai / "A")


async def test_rename_a_folder(catalog: AsyncSession) -> None:
    data: Path = catalog.info["data"]
    (move,) = plan_moves([data / "B"], data / "Bilder")
    await run_moves(_factory(catalog), [move])
    assert (data / "Bilder" / "sub" / "b.jpg").is_file()
    assert (await _paths(catalog))["b.jpg"][0] == str(data / "Bilder" / "sub" / "b.jpg")


async def test_move_an_image_file_with_its_sidecars(catalog: AsyncSession) -> None:
    data: Path = catalog.info["data"]
    (move,) = plan_moves([data / "A" / "a.jpg"], data / "AI")
    assert sorted(t.name for _, t in move.sidecars) == ["a.jpg.xmp", "a.json"]
    await run_moves(_factory(catalog), [move])

    assert sorted(p.name for p in (data / "AI").iterdir()) == ["a.jpg", "a.jpg.xmp", "a.json"]
    assert list((data / "A").iterdir()) == []
    assert (await _paths(catalog))["a.jpg"] == (str(data / "AI" / "a.jpg"), str(data / "AI"), False)
    prompt = await catalog.scalar(select(Prompt))
    assert prompt is not None
    assert (prompt.source_path, prompt.folder) == (str(data / "AI" / "a.json"), str(data / "AI"))


def test_shared_sidecars_stay(tmp_path: Path) -> None:
    _file(tmp_path / "a.jpg")
    _file(tmp_path / "a.png")  # shares a.json and a.xmp
    _file(tmp_path / "a.json")
    _file(tmp_path / "a.xmp")
    (tmp_path / "to").mkdir()
    (move,) = plan_moves([tmp_path / "a.jpg"], tmp_path / "to")
    assert move.sidecars == ()


def test_plan_refuses(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    image = _file(folder / "a.jpg")
    _file(folder / "notes.txt")
    taken = tmp_path / "taken"
    (taken / "f").mkdir(parents=True)
    for sources, target, message in [
        ([tmp_path / "nope"], tmp_path / "x", "does not exist"),
        ([folder], taken, "exists already"),
        ([folder], folder / "inner", "into itself"),
        ([image], folder / "b.jpg", "keep their name"),
        ([folder / "notes.txt"], taken, "only folders and image files"),
        ([folder, image], tmp_path / "new", "is no folder"),
        ([folder], tmp_path / "missing" / "f", "does not exist"),
    ]:
        with pytest.raises(MoveError, match=message):
            plan_moves(sources, target)


async def test_clash_is_found_before_and_undone_after_moving(catalog: AsyncSession) -> None:
    data: Path = catalog.info["data"]
    catalog.add(_image(data / "AI" / "a.jpg"))  # stale catalog entry, no file
    await catalog.flush()
    moves = plan_moves([data / "A" / "a.jpg"], data / "AI")
    with pytest.raises(RelocateError, match="catalog image already"):
        await preview(_factory(catalog), moves)
    with pytest.raises(RelocateError):
        await run_moves(_factory(catalog), moves)
    # the files went back
    assert sorted(p.name for p in (data / "A").iterdir()) == ["a.jpg", "a.jpg.xmp", "a.json"]
    assert list((data / "AI").iterdir()) == []
