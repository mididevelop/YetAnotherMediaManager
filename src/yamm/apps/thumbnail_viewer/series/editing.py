"""Making and changing series: create, add, move, split, leave, dissolve, look up."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from yamm.apps.thumbnail_viewer.catalog import in_folder
from yamm.apps.thumbnail_viewer.models import (
    SERIES_MANUAL,
    CatalogImage,
    CatalogSeries,
)
from yamm.apps.thumbnail_viewer.series.common import CHUNK, SeriesError, natural_key, when_text
from yamm.apps.thumbnail_viewer.series.detection import Proposal
from yamm.shared.database import affected_rows
from yamm.shared.logging import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class SeriesInfo:
    """The series of one image."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    position: int | None = None


async def prune_series(session: AsyncSession) -> int:
    """Dissolve series with fewer than two images and give every series a cover.

    Returns the number of series dissolved.
    """
    small = (
        select(CatalogImage.series_id)
        .where(CatalogImage.series_id.is_not(None))
        .group_by(CatalogImage.series_id)
        .having(func.count() < 2)
    )
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id.in_(small))
        .values(series_id=None, series_pos=None)
    )
    members = select(CatalogImage.id).where(CatalogImage.series_id == CatalogSeries.id)
    removed = await session.execute(
        delete(CatalogSeries).where(~members.exists()).returning(CatalogSeries.id)
    )
    first = (
        select(CatalogImage.id)
        .where(CatalogImage.series_id == CatalogSeries.id)
        .order_by(CatalogImage.series_pos.asc().nulls_last(), CatalogImage.id)
        .limit(1)
        .scalar_subquery()
    )
    cover_is_member = (
        select(CatalogImage.id)
        .where(
            CatalogImage.id == CatalogSeries.cover_id, CatalogImage.series_id == CatalogSeries.id
        )
        .exists()
    )
    await session.execute(
        update(CatalogSeries)
        .where(or_(CatalogSeries.cover_id.is_(None), ~cover_is_member))
        .values(cover_id=first)
    )
    return len(removed.all())


async def set_members(session: AsyncSession, series_id: int | None, ids: Sequence[int]) -> None:
    """Put ``ids`` into series ``series_id`` in this order (``None``: out of their series)."""
    rows = [
        {"id": image_id, "series_id": series_id, "series_pos": None if series_id is None else pos}
        for pos, image_id in enumerate(ids)
    ]
    for start in range(0, len(rows), CHUNK):
        await session.execute(update(CatalogImage), rows[start : start + CHUNK])


async def create_series(
    session: AsyncSession,
    image_ids: Sequence[int],
    *,
    kind: str = SERIES_MANUAL,
    name: str | None = None,
    cover_id: int | None = None,
    ordered: bool = False,
    prune: bool = True,
) -> CatalogSeries:
    """Make a series of ``image_ids``; they leave the series they were in.

    Without ``ordered`` the images are ordered by capture time and name. Raises
    :class:`SeriesError` for fewer than two known images. Without ``prune`` the caller
    calls :func:`prune_series` once after several series.
    """
    wanted = list(dict.fromkeys(image_ids))
    rows = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.taken_at, CatalogImage.filename).where(
                CatalogImage.id.in_(wanted)
            )
        )
    ).all()
    if len(rows) < 2:
        raise SeriesError("a series needs at least two catalog images")
    if ordered:
        known = {r.id for r in rows}
        ids = [i for i in wanted if i in known]
    else:
        by_time = sorted(
            rows, key=lambda r: (r.taken_at is None, r.taken_at or 0, natural_key(r.filename))
        )
        ids = [r.id for r in by_time]
    if cover_id not in ids:
        cover_id = ids[0]
    if name is None or not name.strip():
        first = min((r.taken_at for r in rows if r.taken_at), default=None)
        name = f"Serie · {when_text(first)}"
    series = CatalogSeries(name=name.strip()[:200], kind=kind, cover_id=cover_id)
    session.add(series)
    await session.flush()
    await set_members(session, series.id, ids)
    if prune:
        await prune_series(session)
    return series


async def series_from_folder(
    session: AsyncSession, folder: str, *, recursive: bool = False
) -> list[CatalogSeries]:
    """Make a series of the images of ``folder`` (one per sub-folder if ``recursive``).

    The images are ordered by file name, digit runs as numbers (p2 before p10), and the
    series is named after its folder. Folders with fewer than two images make none;
    the images leave the series they were in.
    """
    folder = folder.rstrip("/")
    rows = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.folder, CatalogImage.filename).where(
                in_folder(folder, recursive), CatalogImage.missing.is_(False)
            )
        )
    ).all()
    by_folder: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for row in rows:
        by_folder[row.folder].append((row.filename, row.id))
    made: list[CatalogSeries] = []
    for path, members in sorted(by_folder.items()):
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (natural_key(m[0]), m[1]))
        made.append(
            await create_series(
                session,
                [image_id for _, image_id in members],
                name=Path(path).name or path,
                ordered=True,
                prune=False,
            )
        )
    if made:
        await prune_series(session)
    return made


async def apply_proposals(session: AsyncSession, proposals: Sequence[Proposal]) -> int:
    """Create the proposed series; images put into a series meanwhile are skipped.

    Returns the number of series created.
    """
    wanted = [i for p in proposals for i in p.image_ids]
    busy: set[int] = set()
    for start in range(0, len(wanted), CHUNK):
        busy |= set(
            await session.scalars(
                select(CatalogImage.id).where(
                    CatalogImage.id.in_(wanted[start : start + CHUNK]),
                    CatalogImage.series_id.is_not(None),
                )
            )
        )
    created = 0
    for proposal in proposals:
        ids = [i for i in proposal.image_ids if i not in busy]
        if len(ids) < 2:
            continue
        try:
            await create_series(
                session,
                ids,
                kind=proposal.kind,
                name=proposal.name,
                cover_id=proposal.cover_id,
                ordered=True,
                prune=False,
            )
        except SeriesError:
            continue
        busy.update(ids)
        created += 1
    await prune_series(session)
    log.info("created %d series from %d proposals", created, len(proposals))
    return created


async def member_ids(session: AsyncSession, series_id: int) -> list[int]:
    """Return the images of a series in series order."""
    return list(
        await session.scalars(
            select(CatalogImage.id)
            .where(CatalogImage.series_id == series_id)
            .order_by(CatalogImage.series_pos.asc().nulls_last(), CatalogImage.id)
        )
    )


async def add_to_series(
    session: AsyncSession,
    series_id: int,
    image_ids: Sequence[int] = (),
    *,
    merge_ids: Sequence[int] = (),
    before_id: int | None = None,
) -> SeriesInfo:
    """Put images and the images of whole series into series ``series_id``.

    ``image_ids`` leave the series they were in; the series ``merge_ids`` are absorbed
    (and dissolve). New images come last, or before the member ``before_id``. The name
    and cover of the series stay. Raises :class:`SeriesError` for an unknown series or a
    ``before_id`` that is not a member.
    """
    if await session.get(CatalogSeries, series_id) is None:
        raise SeriesError(f"unknown series {series_id}")
    absorbed: list[int] = []
    for other in dict.fromkeys(merge_ids):
        if other == series_id:
            continue
        if await session.get(CatalogSeries, other) is None:
            raise SeriesError(f"unknown series {other}")
        absorbed += await member_ids(session, other)
    known = set(
        await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(list(image_ids))))
    )
    new = list(dict.fromkeys([*(i for i in image_ids if i in known), *absorbed]))
    current = await member_ids(session, series_id)
    if before_id is not None and (before_id not in current or before_id in new):
        raise SeriesError(f"image {before_id} is not a place in series {series_id}")
    rest = [i for i in current if i not in set(new)]
    at = rest.index(before_id) if before_id is not None else len(rest)
    await set_members(session, series_id, [*rest[:at], *new, *rest[at:]])
    await prune_series(session)
    info = await get_series(session, series_id)
    assert info is not None
    return info


async def move_in_series(
    session: AsyncSession, series_id: int, image_ids: Sequence[int], before_id: int | None = None
) -> None:
    """Move members of a series before the member ``before_id`` (``None``: to the end).

    The moved images keep their order among themselves. Raises :class:`SeriesError` for
    an unknown series or images that are not members.
    """
    if await session.get(CatalogSeries, series_id) is None:
        raise SeriesError(f"unknown series {series_id}")
    current = await member_ids(session, series_id)
    moved = list(dict.fromkeys(image_ids))
    if not moved or not set(moved) <= set(current):
        raise SeriesError(f"images are not all in series {series_id}")
    if before_id is not None and (before_id not in current or before_id in moved):
        raise SeriesError(f"image {before_id} is not a place in series {series_id}")
    place = {image_id: n for n, image_id in enumerate(current)}
    moved.sort(key=place.__getitem__)
    rest = [i for i in current if i not in set(moved)]
    at = rest.index(before_id) if before_id is not None else len(rest)
    await set_members(session, series_id, [*rest[:at], *moved, *rest[at:]])


async def split_series(
    session: AsyncSession, series_id: int, first_id: int, name: str | None = None
) -> SeriesInfo:
    """Split a series before the member ``first_id``: it and all after it form a new series.

    The new series has the kind of the old one. Raises :class:`SeriesError` for an unknown
    series, a ``first_id`` that is not a member or the first member, or a split that
    leaves only one image in the new series.
    """
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    members = await member_ids(session, series_id)
    if first_id not in members:
        raise SeriesError(f"image {first_id} is not in series {series_id}")
    at = members.index(first_id)
    if at == 0:
        raise SeriesError("the first image cannot start a split")
    tail = members[at:]
    if len(tail) < 2:
        raise SeriesError("a series needs at least two images: the split would leave one")
    new = CatalogSeries(
        name=(name or "").strip()[:200] or f"{series.name[:190]} (2)",
        kind=series.kind,
        cover_id=series.cover_id if series.cover_id in tail else tail[0],
    )
    session.add(new)
    await session.flush()
    await set_members(session, new.id, tail)
    await prune_series(session)
    info = await get_series(session, new.id)
    assert info is not None
    return info


async def expand_stacks(
    session: AsyncSession, image_ids: Sequence[int], *, in_place: bool = False
) -> list[int]:
    """Return ``image_ids`` followed by the other images of the series they belong to.

    With ``in_place`` a series' images instead take the place of its first image in
    ``image_ids``, in series order (as a stack opens in the grid, e.g. for a slideshow).
    """
    ids = list(dict.fromkeys(image_ids))
    members: dict[int, list[int]] = defaultdict(list)  # series -> images in series order
    for start in range(0, len(ids), CHUNK):
        in_series = select(CatalogImage.series_id).where(
            CatalogImage.id.in_(ids[start : start + CHUNK]), CatalogImage.series_id.is_not(None)
        )
        rows = await session.execute(
            select(CatalogImage.id, CatalogImage.series_id)
            .where(CatalogImage.series_id.in_(in_series))
            .order_by(CatalogImage.series_pos.asc().nulls_last(), CatalogImage.id)
        )
        for image_id, series_id in rows:
            if series_id is not None and image_id not in members[series_id]:
                members[series_id].append(image_id)
    if not in_place:
        found = {i for images in members.values() for i in images}
        return ids + sorted(found - set(ids))
    series_of = {i: series_id for series_id, images in members.items() for i in images}
    result: dict[int, None] = {}  # ordered set
    for image_id in ids:
        series_id = series_of.get(image_id)
        for i in members[series_id] if series_id is not None else [image_id]:
            result.setdefault(i)
    return list(result)


async def leave_series(session: AsyncSession, image_ids: Sequence[int]) -> int:
    """Take the images out of their series; return how many were in one."""
    ids = list(image_ids)
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.id.in_(ids), CatalogImage.series_id.is_not(None))
        .values(series_id=None, series_pos=None)
    )
    await prune_series(session)
    return affected_rows(result)


async def dissolve_series(session: AsyncSession, series_id: int) -> int:
    """Delete a series (its images stay); return the number of images it had."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id == series_id)
        .values(series_id=None, series_pos=None)
    )
    await session.delete(series)
    await session.flush()
    return affected_rows(result)


async def change_series(
    session: AsyncSession, series_id: int, *, name: str | None = None, cover_id: int | None = None
) -> CatalogSeries:
    """Rename a series and/or choose its cover (one of its images)."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    if name is not None:
        if not name.strip():
            raise SeriesError("the name must not be empty")
        series.name = name.strip()[:200]
    if cover_id is not None:
        member = await session.scalar(
            select(CatalogImage.series_id).where(CatalogImage.id == cover_id)
        )
        if member != series_id:
            raise SeriesError(f"image {cover_id} is not in series {series_id}")
        series.cover_id = cover_id
    await session.flush()
    return series


async def series_of_images(
    session: AsyncSession, image_ids: Sequence[int]
) -> dict[int, SeriesInfo]:
    """Return the series of each image that is in one."""
    if not image_ids:
        return {}
    member = aliased(CatalogImage)
    size = (
        select(func.count())
        .select_from(member)
        .where(member.series_id == CatalogSeries.id)
        .correlate(CatalogSeries)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            CatalogImage.id,
            CatalogImage.series_pos,
            CatalogSeries.id,
            CatalogSeries.name,
            CatalogSeries.kind,
            CatalogSeries.cover_id,
            size,
        )
        .join(CatalogSeries, CatalogSeries.id == CatalogImage.series_id)
        .where(CatalogImage.id.in_(list(image_ids)))
    )
    return {
        image_id: SeriesInfo(sid, name, kind, count, cover, pos)
        for image_id, pos, sid, name, kind, cover, count in rows
    }


async def get_series(session: AsyncSession, series_id: int) -> SeriesInfo | None:
    """Return one series with its size."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        return None
    count = await session.scalar(select(func.count()).where(CatalogImage.series_id == series_id))
    return SeriesInfo(series.id, series.name, series.kind, count or 0, series.cover_id)
