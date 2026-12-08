"""Catalog sync + multi-tag search against PostgreSQL (rolled back after each test)."""

from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import ColorLabel, DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    RatingOp,
    SortOrder,
    search_images,
    tag_tree,
)
from yamm.apps.thumbnail_viewer.darktable_import import (
    DarktableData,
    DarktableImportProgress,
    import_darktable,
)
from yamm.apps.thumbnail_viewer.editing import ImageEdit, edit_images
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogImageTag, CatalogTag
from yamm.apps.thumbnail_viewer.tagging import rename_tag

from .catalog_data import load_catalog


def _img(dt_id: int, folder: str, rating: int = 1, **kw: object) -> DtImage:
    defaults: dict[str, object] = {
        "width": 100,
        "height": 80,
        "taken_at": datetime(2025, 1, 1) + timedelta(days=dt_id - 1),
        "imported_at": None,
        "changed_at": None,
        "rejected": False,
        "color_labels": (),
        "version": 0,
    }
    defaults.update(kw)
    name = f"img{dt_id}.jpg"
    return DtImage(
        id=dt_id,
        film_id=1,
        filename=name,
        source_path=f"{folder}/{name}",
        local_path=Path(folder) / name,
        rating=rating,
        **defaults,  # type: ignore[arg-type]
    )


TAGS = [DtTag(1, "Beach"), DtTag(2, "Caribbean"), DtTag(3, "bikini|black"), DtTag(4, "bikini|red")]
IMAGES = [
    _img(1, "/pics/a", rating=3, color_labels=(ColorLabel.RED,)),
    _img(2, "/pics/a", rating=1),
    _img(3, "/pics/a/sub", rating=5, rejected=True),
    _img(4, "/pics/a_b", rating=2),
]
LINKS = [
    ImageTag(1, 1),
    ImageTag(1, 2),
    ImageTag(2, 1),
    ImageTag(3, 3),
    ImageTag(4, 4),
    ImageTag(4, 1),
]


async def _sync(session: AsyncSession, images=IMAGES, tags=TAGS, links=LINKS):  # noqa: ANN001, ANN202
    return await load_catalog(session, DarktableData(images, complete_hierarchy(tags), links))


async def _names(session: AsyncSession, f: ImageFilter) -> list[str]:
    result = await search_images(session, f, order=SortOrder.NAME)
    assert result.total == len(result.images)
    return sorted(i.filename for i in result.images)  # order depends on DB collation


async def test_sync_builds_hierarchy_and_assignments(session: AsyncSession) -> None:
    report = await _sync(session)
    assert (report.images, report.tags, report.image_tags) == (4, 5, 6)  # + parent "bikini"
    parent = await session.scalar(select(CatalogTag).where(CatalogTag.path == "bikini"))
    assert parent is not None and parent.darktable_id is None
    children = await session.scalars(
        select(CatalogTag.path).where(CatalogTag.parent_id == parent.id)
    )
    assert sorted(children) == ["bikini|black", "bikini|red"]

    nodes = {n.path: n for n in await tag_tree(session)}
    assert (nodes["bikini"].direct, nodes["bikini"].total) == (0, 2)
    assert (nodes["Beach"].direct, nodes["Beach"].total) == (3, 3)


async def test_multi_tag_and_or(session: AsyncSession) -> None:
    await _sync(session)
    both = ImageFilter(tags=("beach", "Caribbean"), include_rejected=True)
    assert await _names(session, both) == ["img1.jpg"]
    either = ImageFilter(tags=("Beach", "Caribbean"), match_all=False, include_rejected=True)
    assert await _names(session, either) == ["img1.jpg", "img2.jpg", "img4.jpg"]
    unknown = ImageFilter(tags=("Beach", "nope"))
    assert await _names(session, unknown) == []


async def test_parent_tag_matches_children_unless_disabled(session: AsyncSession) -> None:
    await _sync(session)
    assert await _names(session, ImageFilter(tags=("bikini",), include_rejected=True)) == [
        "img3.jpg",
        "img4.jpg",
    ]
    exact = ImageFilter(tags=("bikini",), include_children=False, include_rejected=True)
    assert await _names(session, exact) == []
    combo = ImageFilter(tags=("bikini", "Beach"))
    assert await _names(session, combo) == ["img4.jpg"]


async def test_excluded_tags(session: AsyncSession) -> None:
    await _sync(session)
    everything = ["img1.jpg", "img2.jpg", "img3.jpg", "img4.jpg"]

    async def shown(*exclude: str, **kw: object) -> list[str]:
        f = ImageFilter(exclude_tags=exclude, include_rejected=True, **kw)  # type: ignore[arg-type]
        return await _names(session, f)

    # alone, case-insensitive; any of several excluded tags removes an image
    assert await shown("caribbean") == ["img2.jpg", "img3.jpg", "img4.jpg"]
    assert await shown("Caribbean", "bikini|red") == ["img2.jpg", "img3.jpg"]
    # a parent tag excludes its sub-tags too, unless sub-tags are switched off
    assert await shown("bikini") == ["img1.jpg", "img2.jpg"]
    assert await shown("bikini", include_children=False) == everything
    # together with wanted tags, AND and OR alike
    assert await shown("Caribbean", tags=("Beach",)) == ["img2.jpg", "img4.jpg"]
    either = await shown("bikini", tags=("Beach", "Caribbean"), match_all=False)
    assert either == ["img1.jpg", "img2.jpg"]
    # an unknown excluded tag excludes nothing; a tag both wanted and excluded: nothing
    assert await shown("nope") == everything
    assert await shown("Caribbean", "nope") == ["img2.jpg", "img3.jpg", "img4.jpg"]
    assert await shown("Beach", tags=("Beach",)) == []


async def test_untagged_only(session: AsyncSession) -> None:
    images = [*IMAGES, _img(5, "/pics/b"), _img(6, "/pics/b", rejected=True)]
    await _sync(session, images=images)
    assert await _names(session, ImageFilter(untagged_only=True)) == ["img5.jpg"]
    with_rejected = ImageFilter(untagged_only=True, include_rejected=True)
    assert await _names(session, with_rejected) == ["img5.jpg", "img6.jpg"]
    # removing the last tag makes an image untagged
    img2 = select(CatalogImage.id).where(CatalogImage.filename == "img2.jpg")
    await session.execute(delete(CatalogImageTag).where(CatalogImageTag.image_id.in_(img2)))
    assert await _names(session, ImageFilter(untagged_only=True)) == ["img2.jpg", "img5.jpg"]


async def test_rating_rejected_color_and_folder_filters(session: AsyncSession) -> None:
    await _sync(session)
    assert await _names(session, ImageFilter(min_rating=2)) == ["img1.jpg", "img4.jpg"]
    assert "img3.jpg" in await _names(session, ImageFilter(include_rejected=True))
    assert await _names(session, ImageFilter(color_labels=(ColorLabel.RED,))) == ["img1.jpg"]
    assert await _names(session, ImageFilter(folder="/pics/a")) == ["img1.jpg", "img2.jpg"]
    recursive = ImageFilter(folder="/pics/a", recursive=True, include_rejected=True)
    # "/pics/a_b" must not match "/pics/a" + "%" ('_' is escaped)
    assert await _names(session, recursive) == ["img1.jpg", "img2.jpg", "img3.jpg"]
    # several folders: images of any of them
    both = ImageFilter(folders=("/pics/a/sub", "/pics/a_b"), include_rejected=True)
    assert await _names(session, both) == ["img3.jpg", "img4.jpg"]
    below = ImageFilter(folders=("/pics/a", "/pics/a_b"), recursive=True, include_rejected=True)
    assert await _names(session, below) == ["img1.jpg", "img2.jpg", "img3.jpg", "img4.jpg"]
    flat = ImageFilter(folders=("/pics/a/", "/pics/a_b"), include_rejected=True)
    assert await _names(session, flat) == ["img1.jpg", "img2.jpg", "img4.jpg"]


async def test_first_import_keeps_unused_tags(session: AsyncSession) -> None:
    report = await _sync(session, tags=[*TAGS, DtTag(9, "Unbenutzt")])
    assert (report.images, report.existing_images, report.image_tags) == (4, 0, 6)
    paths = set(await session.scalars(select(CatalogTag.path)))
    assert "Unbenutzt" in paths


async def test_reimport_is_additive_and_keeps_yamm_edits(session: AsyncSession) -> None:
    await _sync(session)
    img1 = await session.scalar(select(CatalogImage).where(CatalogImage.filename == "img1.jpg"))
    assert img1 is not None
    await edit_images(session, [img1.id], ImageEdit(rating=5, add_labels=(3,)))
    beach = await session.scalar(select(CatalogTag).where(CatalogTag.path == "Beach"))
    assert beach is not None
    await rename_tag(session, beach.id, "Strand")

    # Darktable meanwhile: img1 re-rated, a new image tagged "Beach", new tags 6 and 7
    changed = [
        IMAGES[0].__class__(**{
            **{f: getattr(IMAGES[0], f) for f in IMAGES[0].__slots__}, "rating": 1
        }),
        *IMAGES[1:],
        _img(5, "/pics/new"),
    ]  # fmt: skip
    tags = [*TAGS, DtTag(6, "Neu"), DtTag(7, "Unbenutzt")]
    progress = DarktableImportProgress()
    report = await import_darktable(
        session,
        DarktableData(changed, complete_hierarchy(tags), [*LINKS, ImageTag(5, 1), ImageTag(5, 6)]),
        progress,
    )

    assert (report.images, report.existing_images, report.tags, report.image_tags) == (1, 4, 1, 2)
    assert (progress.step, progress.total, progress.checked, progress.imported) == (
        "links",
        5,
        5,
        1,
    )
    assert (progress.tags, progress.image_tags, progress.image_tags_total) == (1, 2, 2)
    await session.refresh(img1)
    assert (img1.rating, img1.color_labels) == (5, [0, 3])  # YAMM edits kept
    paths = set(await session.scalars(select(CatalogTag.path)))
    assert "Strand" in paths and "Beach" not in paths  # renamed tag reused by Darktable id
    assert "Neu" in paths and "Unbenutzt" not in paths  # only tags new images need
    assert await _names(session, ImageFilter(tags=("Strand",))) == [
        "img1.jpg",
        "img2.jpg",
        "img4.jpg",
        "img5.jpg",
    ]


async def test_rating_operators_like_darktable(session: AsyncSession) -> None:
    await _sync(session)  # ratings: img1 3, img2 1, img3 5 (rejected), img4 2
    assert await _names(session, ImageFilter(min_rating=2, rating_op=RatingOp.EQ)) == ["img4.jpg"]
    assert await _names(session, ImageFilter(min_rating=2, rating_op=RatingOp.LE)) == [
        "img2.jpg",
        "img4.jpg",
    ]
    await session.execute(
        update(CatalogImage).where(CatalogImage.filename == "img2.jpg").values(rating=0)
    )
    unrated = ImageFilter(min_rating=0, rating_op=RatingOp.EQ)
    assert await _names(session, unrated) == ["img2.jpg"]
    rejected = ImageFilter(only_rejected=True)
    assert await _names(session, rejected) == ["img3.jpg"]
    # "only rejected" wins over the rating filter's default exclusion
    assert await _names(session, ImageFilter(only_rejected=True, min_rating=5)) == ["img3.jpg"]


async def test_color_labels_any_or_all_and_file_name(session: AsyncSession) -> None:
    await _sync(session)
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.filename == "img4.jpg")
        .values(color_labels=[ColorLabel.RED, ColorLabel.GREEN])
    )
    red_green = (ColorLabel.RED, ColorLabel.GREEN)
    assert await _names(session, ImageFilter(color_labels=red_green)) == ["img1.jpg", "img4.jpg"]
    both = ImageFilter(color_labels=red_green, colors_match_all=True)
    assert await _names(session, both) == ["img4.jpg"]

    assert await _names(session, ImageFilter(filename="IMG4")) == ["img4.jpg"]
    assert await _names(session, ImageFilter(filename=" .jpg ")) == [
        "img1.jpg",
        "img2.jpg",
        "img4.jpg",
    ]
    assert await _names(session, ImageFilter(filename="img%")) == []  # no wildcards
