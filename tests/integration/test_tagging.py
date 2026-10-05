"""YAMM tags: create/rename/delete/assign and survival across Darktable syncs."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import DtTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, search_images, tag_tree, tags_of_images
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.sync import DarktableData, sync_catalog
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    TagLockedError,
    assign_tags,
    delete_tag,
    ensure_tags,
    normalize_path,
    rename_tag,
    unassign_tags,
)

from .test_catalog import IMAGES, LINKS, _sync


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
    assert (nodes["Urlaub"].total, nodes["Urlaub"].editable, nodes["Beach"].editable) == (
        2,
        True,
        False,
    )
    assert nodes["Beach"].direct == 3  # img1 counted once despite two sources

    beach = await _tag(session, "Beach")
    removed = await unassign_tags(session, [ids["img1.jpg"]], [beach.id])
    assert removed == 1
    after = (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]]
    assert "Beach" in after.all and "Beach" not in after.user  # Darktable's stays


async def test_rename_and_delete_only_yamm_tags(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    await assign_tags(session, [ids["img1.jpg"]], ["Urlaub|2025"])
    urlaub = await _tag(session, "Urlaub")

    await rename_tag(session, urlaub.id, "Reisen")
    assert (await _tag(session, "Reisen|2025")).parent_id == urlaub.id
    found = await search_images(session, ImageFilter(tags=("Reisen",)))
    assert [i.filename for i in found.images] == ["img1.jpg"]

    with pytest.raises(TagLockedError):
        await rename_tag(session, (await _tag(session, "Beach")).id, "Strand")
    with pytest.raises(TagLockedError):
        await delete_tag(session, (await _tag(session, "bikini")).id)  # Darktable children
    with pytest.raises(TaggingError):
        await rename_tag(session, urlaub.id, "Beach")  # name clash

    assert await delete_tag(session, urlaub.id) == 2
    assert (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]].user == []


async def test_yamm_tags_survive_darktable_sync(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    await assign_tags(session, [ids["img1.jpg"]], ["Urlaub", "Caribbean|Jamaica"])
    await ensure_tags(session, ["Leer"])

    # Darktable drops "Caribbean" (parent of a YAMM tag) and renames tag 1 "Beach" -> "Strand"
    renamed = [DtTag(1, "Strand"), DtTag(3, "bikini|black"), DtTag(4, "bikini|red")]
    await sync_catalog(session, DarktableData(IMAGES, complete_hierarchy(renamed), LINKS))

    paths = set(await session.scalars(select(CatalogTag.path)))
    assert {"Urlaub", "Leer", "Caribbean", "Caribbean|Jamaica", "Strand"} <= paths
    assert "Beach" not in paths  # no YAMM usage -> removed
    caribbean = await _tag(session, "Caribbean")
    assert (caribbean.darktable_id, caribbean.user_created) == (None, True)
    tags = (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]]
    assert {"Urlaub", "Caribbean|Jamaica"} <= set(tags.user)
    found = await search_images(session, ImageFilter(tags=("Caribbean",)))
    assert [i.filename for i in found.images] == ["img1.jpg"]
