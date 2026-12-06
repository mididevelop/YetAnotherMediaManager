"""Moving a folder's paths in the catalog keeps all YAMM data (``yamm-relocate``)."""

from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.models import CatalogCollection, CatalogImage, CatalogRemoved
from yamm.apps.thumbnail_viewer.relocate import RelocateError, moved_path, relocate
from yamm.apps.upscaler.models import UpscaleResult

from .catalog_data import clear_catalog


def _image(path: Path, **extra: object) -> CatalogImage:
    return CatalogImage(
        path=str(path), source_path=str(path), folder=str(path.parent), filename=path.name, **extra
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


def _embedding(path: Path) -> ImageEmbedding:
    return ImageEmbedding(file_path=str(path), embedding=[0.0] * EMBEDDING_DIM, model_name="r")


@pytest.fixture
async def catalog(session: AsyncSession, tmp_path: Path) -> AsyncSession:
    await clear_catalog(session)
    for table in (ImageEmbedding, UpscaleResult, CatalogRemoved, CatalogCollection):
        for row in await session.scalars(select(table)):
            await session.delete(row)
    old, new = tmp_path / "old", tmp_path / "new"
    (new / "sub").mkdir(parents=True)
    (new / "a.jpg").write_bytes(b"x")  # moved already; b.jpg is lost
    (new / "sub" / "c_x2.jpg").write_bytes(b"x")
    a, b = _image(old / "a.jpg"), _image(old / "b.jpg")
    upscaled = _image(old / "sub" / "c_x2.jpg", original_path=str(old / "sub" / "c.jpg"))
    other = _image(tmp_path / "old2" / "d.jpg")  # same prefix, other folder
    session.add_all([a, b, upscaled, other])
    prompt = _prompt(old / "a.json", "a")
    session.add_all([prompt, _prompt(new / "b.json", "b2")])
    await session.flush()
    session.add(PromptImage(image_id=a.id, prompt_id=prompt.id))
    session.add_all(
        [_embedding(old / "a.jpg"), _embedding(old / "b.jpg"), _embedding(new / "b.jpg")]
    )
    session.add(
        UpscaleResult(
            source_path=str(old / "sub" / "c.jpg"),
            output_path=str(old / "sub" / "c_x2.jpg"),
            model="m",
            scale=2,
        )
    )
    session.add(CatalogRemoved(darktable_id=7, path=str(old / "gone.jpg"), action="remove"))
    session.add(CatalogCollection(name="Alt", filter={"folder": str(old / "sub"), "rating": 3}))
    await session.flush()
    session.info["root"] = tmp_path
    return session


def test_moved_path_matches_whole_components() -> None:
    assert moved_path("/a/b", "/a/b", "/x") == "/x"
    assert moved_path("/a/b/c.jpg", "/a/b", "/x/y") == "/x/y/c.jpg"
    assert moved_path("/a/bc.jpg", "/a/b", "/x") is None


async def test_relocate_moves_every_stored_path(catalog: AsyncSession) -> None:
    root: Path = catalog.info["root"]
    old, new = root / "old", root / "new"
    report = await relocate(catalog, f"{old}/", str(new))

    assert (report.images, report.found, report.prompts, report.embeddings) == (3, 2, 1, 1)
    assert (report.upscales, report.removed, report.collections, report.replaced) == (1, 1, 1, 1)
    catalog.expire_all()
    rows = {i.filename: i for i in await catalog.scalars(select(CatalogImage))}
    assert (rows["a.jpg"].path, rows["a.jpg"].folder) == (str(new / "a.jpg"), str(new))
    assert rows["a.jpg"].source_path == str(new / "a.jpg")
    assert (rows["a.jpg"].missing, rows["b.jpg"].missing, rows["c_x2.jpg"].missing) == (
        False,
        True,
        False,
    )
    assert rows["c_x2.jpg"].original_path == str(new / "sub" / "c.jpg")
    assert rows["d.jpg"].path == str(root / "old2" / "d.jpg")  # untouched

    prompt = await catalog.scalar(select(Prompt).where(Prompt.key == "a"))
    assert prompt is not None and prompt.source_path == str(new / "a.json")
    assert await catalog.scalar(select(PromptImage.prompt_id).where(
        PromptImage.image_id == rows["a.jpg"].id
    )) == prompt.id  # fmt: skip
    # b.jpg had an embedding at the new place already: the old one gave way
    assert sorted(await catalog.scalars(select(ImageEmbedding.file_path))) == [
        str(new / "a.jpg"),
        str(new / "b.jpg"),
    ]
    upscale = await catalog.scalar(select(UpscaleResult))
    assert upscale is not None and upscale.output_path == str(new / "sub" / "c_x2.jpg")
    assert await catalog.scalar(select(CatalogRemoved.path)) == str(new / "gone.jpg")
    collection = await catalog.scalar(select(CatalogCollection))
    assert collection is not None
    assert collection.filter == {"folder": str(new / "sub"), "rating": 3}


async def test_relocate_refuses_clashing_images(catalog: AsyncSession) -> None:
    root: Path = catalog.info["root"]
    catalog.add(_image(root / "new" / "a.jpg"))  # the new folder was imported as well
    await catalog.flush()
    with pytest.raises(RelocateError, match="1 images would take the path"):
        await relocate(catalog, str(root / "old"), str(root / "new"))


async def test_relocate_refuses_when_nothing_is_found(catalog: AsyncSession) -> None:
    root: Path = catalog.info["root"]
    with pytest.raises(RelocateError, match="none of the 3 images is found"):
        await relocate(catalog, str(root / "old"), str(root / "typo"))
    report = await relocate(catalog, str(root / "old"), str(root / "typo"), force=True)
    assert (report.images, report.found) == (3, 0)


@pytest.mark.parametrize(("old", "new"), [("/a", "/a/b"), ("/a/b", "/a"), ("/a", "/"), ("a", "/b")])
async def test_relocate_refuses_overlapping_or_invalid_folders(
    catalog: AsyncSession, old: str, new: str
) -> None:
    with pytest.raises(RelocateError):
        await relocate(catalog, old, new)


async def test_relocate_moves_hidden_and_variant_folders(catalog: AsyncSession) -> None:
    root: Path = catalog.info["root"]
    old, new = root / "old", root / "new"
    hidden = [str(old / "sub"), str(old), str(root / "old2"), "/elsewhere"]
    await catalog.execute(
        text(
            "INSERT INTO catalog_info (id, name, protect_files, hidden_dirs, variant_dirs)"
            " VALUES (1, 'T', false, :dirs, :variants)"
            " ON CONFLICT (id) DO UPDATE SET hidden_dirs = EXCLUDED.hidden_dirs,"
            " variant_dirs = EXCLUDED.variant_dirs"
        ),
        {"dirs": hidden, "variants": [str(old / "sub"), "/other"]},
    )
    await relocate(catalog, str(old), str(new))

    moved = await catalog.scalar(text("SELECT hidden_dirs FROM catalog_info WHERE id = 1"))
    # same prefix (old2) and other folders stay; the result is sorted
    assert moved == sorted(["/elsewhere", str(new), str(new / "sub"), str(root / "old2")])
    # the variant folders of the duplicate scan follow the same way
    variants = await catalog.scalar(text("SELECT variant_dirs FROM catalog_info WHERE id = 1"))
    assert variants == sorted(["/other", str(new / "sub")])
