"""Where catalog images were taken: store, change and list positions (``specs/gps.md``).

The position comes from the file's EXIF data (folder import, the catalog check's
one-time read), from Darktable, from an exchange or is set by hand. ``gps_source``
remembers where it came from; ``user`` with no coordinates means removed by hand, and
nothing brings such a position back.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Float, String, column, func, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.catalog import ImageFilter, image_id_query
from yamm.apps.thumbnail_viewer.models import GPS_EXIF, GPS_USER, CatalogImage
from yamm.shared.database import affected_rows, table_of
from yamm.shared.exif import location_fields
from yamm.shared.geo import GeoPoint, point_or_none

#: at most this many points go to the map at once
MAX_POINTS = 200_000
#: positions given to images per statement
_CHUNK = 1000


def image_location(image: CatalogImage) -> GeoPoint | None:
    """Return where ``image`` was taken (``None``: unknown or removed)."""
    return point_or_none(image.gps_latitude, image.gps_longitude, image.gps_altitude)


def location_record(image: CatalogImage) -> dict[str, Any] | None:
    """Return the position as an export record (``None``: unknown)."""
    point = image_location(image)
    if point is None:
        return None
    return {
        "latitude": point.latitude,
        "longitude": point.longitude,
        "altitude": point.altitude,
        "source": image.gps_source,
    }


def location_columns(point: GeoPoint | None, source: str | None) -> dict[str, Any]:
    """Return the ``gps_*`` column values for ``point`` from ``source``."""
    return location_fields(point) | {"gps_source": source}


def removed_by_hand(image: CatalogImage) -> bool:
    """Whether the position of ``image`` was removed by hand (it stays removed)."""
    return image.gps_source == GPS_USER and image.gps_latitude is None


async def set_location(
    session: AsyncSession, image_ids: Sequence[int], point: GeoPoint | None
) -> list[int]:
    """Give the images ``point`` (``None``: remove their position) by hand; return their ids.

    The caller records the change for undo and commits.
    """
    ids = sorted(set(image_ids))
    if not ids:
        return []
    point = point.rounded() if point is not None else None
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.id.in_(ids))
        .values(**location_columns(point, GPS_USER))
        .returning(CatalogImage.id)
    )
    return sorted(result.scalars().all())


@dataclass(frozen=True, slots=True)
class MapPoint:
    """A catalog image on the map."""

    id: int
    latitude: float
    longitude: float


async def map_points(
    session: AsyncSession, f: ImageFilter, limit: int = MAX_POINTS
) -> tuple[list[MapPoint], bool]:
    """Return the images matching ``f`` that have a position (at most ``limit``).

    The second value tells whether there were more.
    """
    ids = await image_id_query(session, f)
    if ids is None:
        return [], False
    rows = await session.execute(
        select(CatalogImage.id, CatalogImage.gps_latitude, CatalogImage.gps_longitude)
        .where(CatalogImage.id.in_(ids.scalar_subquery()), CatalogImage.gps_latitude.is_not(None))
        .order_by(CatalogImage.id)
        .limit(limit + 1)
    )
    # the constraints keep longitude set wherever latitude is
    points = [MapPoint(i, lat, lon) for i, lat, lon in rows if lat is not None and lon is not None]
    return points[:limit], len(points) > limit


async def paths_of(session: AsyncSession, image_ids: Sequence[int]) -> list[str]:
    """Return the files of the images (each once, sorted)."""
    ids = sorted(set(image_ids))
    if not ids:
        return []
    found = await session.scalars(
        select(CatalogImage.path).where(CatalogImage.id.in_(ids)).distinct()
    )
    return sorted(found.all())


async def located_count(session: AsyncSession) -> int:
    """Return the number of catalog images with a position."""
    stmt = select(func.count()).where(CatalogImage.gps_latitude.is_not(None))
    return await session.scalar(stmt) or 0


async def fill_locations(
    session: AsyncSession, positions: Mapping[str, GeoPoint], source: str = GPS_EXIF
) -> int:
    """Give the images at these paths their position unless they have one (or had).

    Only images whose position was never read (``gps_source IS NULL``) are changed.
    Returns the rows changed.
    """
    if not positions:
        return 0
    table = table_of(CatalogImage)
    changed = 0
    items = list(positions.items())
    for start in range(0, len(items), _CHUNK):
        data = values(
            column("file", String),
            column("lat", Float),
            column("lon", Float),
            column("alt", Float),
            name="file_positions",
        ).data(
            [
                (path, p.latitude, p.longitude, p.altitude)
                for path, p in items[start : start + _CHUNK]
            ]
        )
        result = await session.execute(
            update(table)
            .where(table.c.path == data.c.file, table.c.gps_source.is_(None))
            .values(
                gps_latitude=data.c.lat,
                gps_longitude=data.c.lon,
                gps_altitude=data.c.alt,
                gps_source=source,
            )
        )
        changed += affected_rows(result)
    return changed
