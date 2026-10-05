"""Tags: create, rename, delete, assign; imported and own tags are equally editable."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.catalog import ImageFilter, search_images, tag_tree, tags_of_images
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    assign_tags,
    delete_tag,
    ensure_tags,
    normalize_path,
    rename_tag,
    unassign_tags,
)

from .test_catalog import _sync


async def _ids(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(CatalogImage.filename, CatalogImage.id))
    return dict(rows.all())


async def _tag(session: AsyncSession, path: str) -> CatalogTag:
    tag = await session.scalar(select(CatalogTag).where(CatalogTag.path == path))
    assert tag is not None, path
    return tag


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(" Urlaub |  2025 ", "Urlaub|2025"), ("a  b", "a b")],
)
def test_normalize_path(raw: str, expected: str) -> None:
    assert normalize_path(raw) == expected


@pytest.mark.parametrize("raw", ["", "a||b", "|a", "darktable|x", "Darktable"])
def test_normalize_path_rejects(raw: str) -> None:
    with pytest.raises(TaggingError):
        normalize_path(raw)


async def test_new_tag_reuses_darktable_parent_case_insensitively(session: AsyncSession) -> None:
    await _sync(session)
    (tag,) = await ensure_tags(session, ["beach | Sunset"])
    assert (tag.path, tag.depth, tag.user_created) == ("Beach|Sunset", 1, True)
    assert tag.parent_id == (await _tag(session, "Beach")).id
    (again,) = await ensure_tags(session, ["BEACH|sunset"])
    assert again.id == tag.id


async def test_assign_filter_and_unassign(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    await assign_tags(session, [ids["img1.jpg"], ids["img2.jpg"]], ["Urlaub|2025", "Beach"])

    tags = (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]]
    assert tags.all == ["Beach", "Caribbean", "Urlaub|2025"]  # Beach not duplicated
    assert tags.user == ["Beach", "Urlaub|2025"]

    found = await search_images(session, ImageFilter(tags=("Urlaub",)))
    assert sorted(i.filename for i in found.images) == ["img1.jpg", "img2.jpg"]
    nodes = {n.path: n for n in await tag_tree(session)}
    assert nodes["Urlaub"].total == 2
    assert nodes["Beach"].direct == 3  # img1 counted once despite two sources

    # every assignment can be removed, the imported one included
    beach = await _tag(session, "Beach")
    removed = await unassign_tags(session, [ids["img1.jpg"]], [beach.id])
    assert removed == 2  # imported + own
    after = (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]]
    assert "Beach" not in after.all


async def test_rename_and_delete_any_tag(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    await assign_tags(session, [ids["img1.jpg"]], ["Urlaub|2025"])
    urlaub = await _tag(session, "Urlaub")

    await rename_tag(session, urlaub.id, "Reisen")
    assert (await _tag(session, "Reisen|2025")).parent_id == urlaub.id
    found = await search_images(session, ImageFilter(tags=("Reisen",)))
    assert [i.filename for i in found.images] == ["img1.jpg"]

    # imported tags are editable as well
    await rename_tag(session, (await _tag(session, "Beach")).id, "Strand")
    found = await search_images(session, ImageFilter(tags=("Strand",)))
    assert len(found.images) == 3
    assert await delete_tag(session, (await _tag(session, "bikini")).id) == 3
    assert await search_images(session, ImageFilter(tags=("bikini",))) == found.__class__([], 0)
    with pytest.raises(TaggingError):
        await rename_tag(session, urlaub.id, "Strand")  # name clash

    assert await delete_tag(session, urlaub.id) == 2
    assert (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]].user == []
