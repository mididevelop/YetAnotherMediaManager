"""The overview of all series: list, peculiarities, repair, dissolve and merge several."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Result, Subquery, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.models import (
    SERIES_KINDS,
    CatalogImage,
    CatalogSeries,
)
from yamm.apps.thumbnail_viewer.series.common import SeriesError
from yamm.apps.thumbnail_viewer.series.editing import (
    SeriesInfo,
    add_to_series,
    member_ids,
    prune_series,
    set_members,
)


@dataclass(slots=True)
class SeriesSummary:
    """One series of the overview: size, time span and number of folders."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    first_taken: datetime | None
    last_taken: datetime | None
    folders: int
    #: peculiarities (:data:`SERIES_ISSUES`) of the series
    issues: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SeriesPage:
    """A page of the series overview and the number of series that match."""

    total: int
    items: list[SeriesSummary]


#: sort orders of :func:`list_series`
SERIES_SORTS = ("name", "size", "date", "created")


#: peculiarities of a series: only two images, images in several folders, no (valid)
#: cover image, positions that are not 0, 1, 2 ... without gaps
SERIES_ISSUES = ("pair", "folders", "cover", "gaps")
#: the issues :func:`repair_series` can fix
REPAIRABLE_ISSUES = ("cover", "gaps")


def _stats() -> Subquery:
    """Return one row per series: size, time span, folders and a flag per issue."""
    size = func.count(CatalogImage.id)
    folders = func.count(func.distinct(CatalogImage.folder))
    pos = CatalogImage.series_pos
    cover_ok = func.coalesce(func.bool_or(CatalogImage.id == CatalogSeries.cover_id), False)
    in_order = func.coalesce(
        and_(func.count(func.distinct(pos)) == size, func.min(pos) == 0, func.max(pos) == size - 1),
        False,
    )
    return (
        select(
            CatalogSeries.id.label("id"),
            CatalogSeries.name.label("name"),
            CatalogSeries.kind.label("kind"),
            CatalogSeries.created_at.label("created_at"),
            size.label("size"),
            CatalogSeries.cover_id.label("cover_id"),
            func.min(CatalogImage.taken_at).label("first_taken"),
            func.max(CatalogImage.taken_at).label("last_taken"),
            folders.label("folders"),
            (size == 2).label("pair"),
            (folders > 1).label("many_folders"),
            (CatalogSeries.cover_id.is_(None) | ~cover_ok).label("no_cover"),
            (~in_order).label("gaps"),
        )
        .outerjoin(CatalogImage, CatalogImage.series_id == CatalogSeries.id)
        .group_by(CatalogSeries.id)
        .subquery()
    )


def _issue_flags(stats: Subquery) -> dict[str, ColumnElement[bool]]:
    return {
        "pair": stats.c.pair,
        "folders": stats.c.many_folders,
        "cover": stats.c.no_cover,
        "gaps": stats.c.gaps,
    }


async def list_series(
    session: AsyncSession,
    *,
    query: str | None = None,
    kind: str | None = None,
    issue: str | None = None,
    sort: str = "date",
    descending: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> SeriesPage:
    """Return a page of all series with their size, time span and peculiarities.

    ``query`` matches the name (case-insensitive substring), ``kind`` is one of the
    ``SERIES_*`` kinds, ``issue`` one of :data:`SERIES_ISSUES` or ``"any"`` (only series
    with that peculiarity), ``sort`` one of :data:`SERIES_SORTS` (ties by id). Raises
    :class:`SeriesError` for an invalid ``sort``, ``kind`` or ``issue``.
    """
    if sort not in SERIES_SORTS:
        raise SeriesError(f"invalid sort {sort!r}")
    if kind is not None and kind not in SERIES_KINDS:
        raise SeriesError(f"invalid kind {kind!r}")
    if issue is not None and issue != "any" and issue not in SERIES_ISSUES:
        raise SeriesError(f"invalid issue {issue!r}")
    stats = _stats()
    flags = _issue_flags(stats)
    order = {
        "name": func.lower(stats.c.name),
        "size": stats.c.size,
        "date": stats.c.first_taken,
        "created": stats.c.created_at,
    }[sort]
    where = []
    if query and query.strip():
        needle = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(stats.c.name.ilike(f"%{needle}%", escape="\\"))
    if kind is not None:
        where.append(stats.c.kind == kind)
    if issue == "any":
        where.append(or_(*flags.values()))
    elif issue is not None:
        where.append(flags[issue])
    total = await session.scalar(select(func.count()).select_from(stats).where(*where))
    direction = order.desc().nulls_last() if descending else order.asc().nulls_last()
    rows: Result[*tuple[Any, ...]] = await session.execute(
        select(
            stats.c.id,
            stats.c.name,
            stats.c.kind,
            stats.c.size,
            stats.c.cover_id,
            stats.c.first_taken,
            stats.c.last_taken,
            stats.c.folders,
            *flags.values(),
        )
        .where(*where)
        .order_by(direction, stats.c.id)
        .limit(limit)
        .offset(offset)
    )
    names = list(flags)
    items = [
        SeriesSummary(
            series_id,
            name,
            kind,
            size,
            cover_id,
            first_taken,
            last_taken,
            folders,
            issues=[n for n, on in zip(names, found, strict=True) if on],
        )
        for series_id, name, kind, size, cover_id, first_taken, last_taken, folders, *found in rows
    ]
    return SeriesPage(total or 0, items)


async def series_issue_counts(session: AsyncSession) -> dict[str, int]:
    """Return how many series show each peculiarity (:data:`SERIES_ISSUES`)."""
    stats = _stats()
    flags = _issue_flags(stats)
    row = (
        await session.execute(
            select(*(func.count().filter(flag) for flag in flags.values())).select_from(stats)
        )
    ).one()
    return dict(zip(flags, row, strict=True))


async def repair_series(session: AsyncSession, series_ids: Sequence[int] | None = None) -> int:
    """Renumber series with gaps and give series without a valid cover one.

    Only series with the issues in :data:`REPAIRABLE_ISSUES` are touched (``series_ids``
    narrows the renumbering down, ``None``: all; covers are checked for the whole catalog);
    returns how many series it renumbered. Series left with fewer than two
    images are dissolved on the way.
    """
    stats = _stats()
    found = select(stats.c.id).where(or_(stats.c.no_cover, stats.c.gaps))
    if series_ids is not None:
        found = found.where(stats.c.id.in_(list(series_ids)))
    ids = list(await session.scalars(found))
    for series_id in ids:
        await set_members(session, series_id, await member_ids(session, series_id))
    await prune_series(session)
    return len(ids)


async def dissolve_many(session: AsyncSession, series_ids: Sequence[int]) -> int:
    """Dissolve several series (their images stay); return the number of series dissolved.

    Unknown ids are skipped.
    """
    ids = list(dict.fromkeys(series_ids))
    if not ids:
        return 0
    known = list(await session.scalars(select(CatalogSeries.id).where(CatalogSeries.id.in_(ids))))
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id.in_(known))
        .values(series_id=None, series_pos=None)
    )
    await session.execute(delete(CatalogSeries).where(CatalogSeries.id.in_(known)))
    await session.flush()
    return len(known)


async def merge_series(
    session: AsyncSession, target_id: int, series_ids: Sequence[int]
) -> SeriesInfo:
    """Absorb the series ``series_ids`` into ``target_id`` (name and cover of the target stay).

    Raises :class:`SeriesError` for an unknown series or when nothing but the target is given.
    """
    others = [i for i in dict.fromkeys(series_ids) if i != target_id]
    if not others:
        raise SeriesError("give at least one other series to merge")
    return await add_to_series(session, target_id, merge_ids=others)
