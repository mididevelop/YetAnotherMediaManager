"""Tags: create, rename, delete, assign; imported and own tags are equally editable."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.captioner.models import TagProposal
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, search_images, tag_tree, tags_of_images
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    assign_tags,
    delete_tag,
    ensure_tags,
    merge_tag,
    normalize_path,
    rename_tag,
    set_synonyms,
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
    gone = await search_images(session, ImageFilter(tags=("bikini",)))
    assert (gone.images, gone.total, gone.total_size) == ([], 0, 0)
    with pytest.raises(TaggingError):
        await rename_tag(session, urlaub.id, "Strand")  # name clash

    assert await delete_tag(session, urlaub.id) == 2
    assert (await tags_of_images(session, [ids["img1.jpg"]]))[ids["img1.jpg"]].user == []


async def test_synonyms_lead_to_their_tag(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    await assign_tags(session, [ids["img1.jpg"]], ["Orte|Terrasse"])
    terrasse = await _tag(session, "Orte|Terrasse")

    tag = await set_synonyms(session, terrasse.id, [" Veranda ", "veranda", "terrace", "Terrasse"])
    assert tag.synonyms == ["Veranda", "terrace"]  # repeats and the own name dropped
    nodes = {n.path: n for n in await tag_tree(session)}
    assert nodes["Orte|Terrasse"].synonyms == ("Veranda", "terrace")

    # typing a synonym gives the tag, no new "Veranda" tag
    (found,) = await ensure_tags(session, ["VERANDA"])
    assert found.id == terrasse.id
    await assign_tags(session, [ids["img2.jpg"]], ["veranda"])
    assert (
        "Orte|Terrasse" in (await tags_of_images(session, [ids["img2.jpg"]]))[ids["img2.jpg"]].all
    )
    assert await session.scalar(select(CatalogTag).where(CatalogTag.name == "Veranda")) is None

    (moebel,) = await ensure_tags(session, ["Möbel"])
    with pytest.raises(TaggingError, match="already a synonym"):
        await set_synonyms(session, moebel.id, ["Veranda"])
    with pytest.raises(TaggingError, match="merge"):
        await set_synonyms(session, moebel.id, ["orte"])  # names another tag
    with pytest.raises(TaggingError):
        await set_synonyms(session, moebel.id, ["a|b"])
    assert (await set_synonyms(session, terrasse.id, [])).synonyms == []


async def test_merge_moves_images_sub_tags_and_proposals(session: AsyncSession) -> None:
    await _sync(session)
    ids = await _ids(session)
    img1, img2 = ids["img1.jpg"], ids["img2.jpg"]
    await assign_tags(session, [img1], ["Veranda", "Veranda|Holz", "Veranda|Abends"])
    await assign_tags(session, [img2], ["Orte|Terrasse|Holz", "Veranda"])
    veranda = await _tag(session, "Veranda")
    await set_synonyms(session, veranda.id, ["porch"])
    session.add(TagProposal(image_id=img2, tag_id=veranda.id))
    await session.flush()
    terrasse = await _tag(session, "Orte|Terrasse")
    holz = await _tag(session, "Orte|Terrasse|Holz")

    with pytest.raises(TaggingError):
        await merge_tag(session, (await _tag(session, "Orte")).id, terrasse.id)  # own sub-tag
    merged = await merge_tag(session, veranda.id, terrasse.id)

    assert merged.synonyms == ["Veranda", "porch"]
    paths = {n.path: n for n in await tag_tree(session)}
    assert not any(p.startswith("Veranda") for p in paths)
    assert paths["Orte|Terrasse|Holz"].id == holz.id  # same name: merged, not moved
    abends = paths["Orte|Terrasse|Abends"]
    assert (abends.depth, abends.parent_id) == (2, terrasse.id)
    assert paths["Orte|Terrasse"].direct == 2
    assert paths["Orte|Terrasse|Holz"].direct == 2
    tags = (await tags_of_images(session, [img1]))[img1].user
    assert tags == ["Orte|Terrasse", "Orte|Terrasse|Abends", "Orte|Terrasse|Holz"]
    found = await search_images(session, ImageFilter(tags=("Orte|Terrasse",)))
    assert sorted(i.filename for i in found.images) == ["img1.jpg", "img2.jpg"]
    proposals = (await session.execute(select(TagProposal.image_id, TagProposal.tag_id))).all()
    assert proposals == [(img2, terrasse.id)]

    # an imported tag hands its Darktable id over: a later import finds the remaining tag
    imported = await session.scalar(
        select(CatalogTag)
        .where(CatalogTag.darktable_id.is_not(None), CatalogTag.parent_id.is_(None))
        .order_by(CatalogTag.path)
        .limit(1)
    )
    assert imported is not None
    darktable_id, name = imported.darktable_id, imported.name
    merged = await merge_tag(session, imported.id, terrasse.id)
    assert merged.darktable_id == darktable_id
    assert merged.synonyms[-1] == name
