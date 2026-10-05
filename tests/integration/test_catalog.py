"""Catalog sync + multi-tag search against PostgreSQL (rolled back after each test)."""

from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import ColorLabel, DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, SortOrder, search_images, tag_tree
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.sync import DarktableData, sync_catalog


def _img(dt_id: int, folder: str, rating: int = 1, **kw: object) -> DtImage:
    defaults: dict[str, object] = {
        "width": 100,
        "height": 80,
        "taken_at": datetime(2025, 1, dt_id),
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
    # start from an empty catalog inside the rolled-back transaction
    await sync_catalog(session, DarktableData(images=[], tags=[], image_tags=[]))
    return await sync_catalog(session, DarktableData(images, complete_hierarchy(tags), links))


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


async def test_rating_rejected_color_and_folder_filters(session: AsyncSession) -> None:
    await _sync(session)
    assert await _names(session, ImageFilter(min_rating=2)) == ["img1.jpg", "img4.jpg"]
    assert "img3.jpg" in await _names(session, ImageFilter(include_rejected=True))
    assert await _names(session, ImageFilter(color_labels=(ColorLabel.RED,))) == ["img1.jpg"]
    assert await _names(session, ImageFilter(folder="/pics/a")) == ["img1.jpg", "img2.jpg"]
    recursive = ImageFilter(folder="/pics/a", recursive=True, include_rejected=True)
    # "/pics/a_b" must not match "/pics/a" + "%" ('_' is escaped)
    assert await _names(session, recursive) == ["img1.jpg", "img2.jpg", "img3.jpg"]


async def test_resync_removes_vanished_rows_and_renames_tags(session: AsyncSession) -> None:
    await _sync(session)
    renamed = [DtTag(1, "Strand"), DtTag(2, "Caribbean")]
    report = await sync_catalog(
        session, DarktableData(IMAGES[:2], complete_hierarchy(renamed), LINKS[:3])
    )
    assert (report.images, report.removed_images, report.removed_tags) == (2, 2, 4)
    assert await session.scalar(select(func.count()).select_from(CatalogImage)) == 2
    assert await _names(session, ImageFilter(tags=("Strand",))) == ["img1.jpg", "img2.jpg"]
    assert await _names(session, ImageFilter(tags=("Beach",))) == []
