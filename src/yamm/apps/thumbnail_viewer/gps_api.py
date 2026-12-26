"""Where catalog images were taken: map points, place names, set by hand (``/api/gps``).

See ``specs/gps.md``. Reading works in every catalog; setting a position and
downloading the place names need the feature ``gps`` (catalog types "Fotografie" and
"Gemischt"). A position is metadata: file protection does not refuse it, and YAMM never
writes it into the image file.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator

from yamm.apps.thumbnail_viewer.deps import (
    SessionDep,
    StateDep,
    UndoGroup,
    offers_feature,
    require_feature,
)
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.locations import (
    MAX_POINTS,
    located_count,
    map_points,
    paths_of,
    set_location,
)
from yamm.apps.thumbnail_viewer.schemas import FilterIn
from yamm.apps.thumbnail_viewer.undo import ACTION_EDIT, capture, record_changes
from yamm.shared.catalog_profile import Feature
from yamm.shared.geo import GeoError, GeoPoint, parse_point
from yamm.shared.geonames import ATTRIBUTION, GeoNamesError, download, load_index, place_of

router = APIRouter(prefix="/api/gps", tags=["gps"])


class GeoNamesOut(BaseModel):
    """Whether the place names are there."""

    available: bool
    #: places known (0 without the data)
    places: int = 0
    attribution: str = ATTRIBUTION


class GpsStatusOut(BaseModel):
    """What the map needs to know."""

    #: the catalog type offers the map and setting positions
    offered: bool
    #: images of the catalog with a position
    located: int
    tile_url: str
    tile_attribution: str
    geonames: GeoNamesOut


class PointsRequest(BaseModel):
    """The images of a catalog filter, for the map."""

    filter: FilterIn = Field(default_factory=FilterIn)


class PointsOut(BaseModel):
    """Images with a position: ``[id, latitude, longitude]`` each."""

    points: list[tuple[int, float, float]]
    #: there were more than :data:`MAX_POINTS`
    truncated: bool = False


class IdsRequest(BaseModel):
    """Some catalog images."""

    image_ids: list[int] = Field(min_length=1, max_length=MAX_POINTS)


class PathsOut(BaseModel):
    """The files of some catalog images."""

    paths: list[str]


class PointOut(BaseModel):
    """A position (degrees, metres)."""

    latitude: float
    longitude: float
    altitude: float | None = None


class ParseRequest(BaseModel):
    """Coordinates as typed or pasted (decimal, degrees with ``°'"``, map link)."""

    text: str = Field(min_length=1, max_length=2000)


class LocationRequest(BaseModel):
    """A position for images; ``latitude`` and ``longitude`` ``None``: remove it."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    altitude: float | None = Field(default=None, ge=-12_000, le=100_000)

    @model_validator(mode="after")
    def _both_or_none(self) -> LocationRequest:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("give latitude and longitude, or neither to remove the position")
        return self

    def point(self) -> GeoPoint | None:
        """Return the position (``None``: remove it)."""
        if self.latitude is None or self.longitude is None:
            return None
        return GeoPoint(self.latitude, self.longitude, self.altitude)


class LocationOut(BaseModel):
    """Images whose position was set or removed."""

    image_ids: list[int]
    position: PointOut | None


class PlaceOut(BaseModel):
    """The place nearest to a position."""

    name: str
    country_code: str
    region: str | None = None
    distance_km: float


def _geonames(state: StateDep) -> GeoNamesOut:
    index = load_index(state.settings.gps.geonames_dir)
    return GeoNamesOut(available=index is not None, places=len(index) if index else 0)


@router.get("/status")
async def gps_status(
    state: StateDep,
    session: SessionDep,
    offered: bool = Depends(offers_feature(Feature.GPS)),  # noqa: FBT001 - a dependency
) -> GpsStatusOut:
    """Return whether the map is offered, the tile server and the place names' state."""
    gps = state.settings.gps
    return GpsStatusOut(
        offered=offered,
        located=await located_count(session),
        tile_url=gps.tile_url,
        tile_attribution=gps.tile_attribution,
        geonames=await asyncio.to_thread(_geonames, state),
    )


@router.post("/points")
async def points(body: PointsRequest, session: SessionDep) -> PointsOut:
    """Return the images of the filter that have a position (series not stacked)."""
    f = to_filter(body.filter.model_copy(update={"stack": False}))
    found, truncated = await map_points(session, f)
    return PointsOut(points=[(p.id, p.latitude, p.longitude) for p in found], truncated=truncated)


@router.post("/paths")
async def image_paths(body: IdsRequest, session: SessionDep) -> PathsOut:
    """Return the files of the images, to show them in the catalog."""
    return PathsOut(paths=await paths_of(session, body.image_ids))


@router.post("/parse")
async def parse(body: ParseRequest) -> PointOut:
    """Read typed or pasted coordinates (422 with a German message if there are none)."""
    try:
        point = parse_point(body.text)
    except GeoError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return PointOut(latitude=point.latitude, longitude=point.longitude)


@router.put("/location", dependencies=[Depends(require_feature(Feature.GPS))])
async def put_location(
    body: LocationRequest, session: SessionDep, undo_group: UndoGroup = None
) -> LocationOut:
    """Give the images a position by hand, or remove it (undoable)."""
    point = body.point()
    before = await capture(session, body.image_ids)
    changed = await set_location(session, body.image_ids, point)
    if not changed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such images")
    after = await capture(session, changed)
    await record_changes(session, ACTION_EDIT, before, after, undo_group)
    stored = point.rounded() if point else None
    return LocationOut(
        image_ids=changed,
        position=PointOut(
            latitude=stored.latitude, longitude=stored.longitude, altitude=stored.altitude
        )
        if stored
        else None,
    )


@router.get("/place")
async def place(
    state: StateDep,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
) -> PlaceOut | None:
    """Return the place nearest to the position (``null``: none near, or no place names)."""
    found = await asyncio.to_thread(place_of, state.settings.gps.geonames_dir, lat, lon)
    if found is None:
        return None
    return PlaceOut(
        name=found.name,
        country_code=found.country_code,
        region=found.region,
        distance_km=found.distance_km,
    )


@router.post("/geonames", dependencies=[Depends(require_feature(Feature.GPS))])
async def download_geonames(state: StateDep) -> GeoNamesOut:
    """Download the place names from GeoNames (about 10 MB, takes some seconds)."""
    directory = state.settings.gps.geonames_dir
    try:
        await asyncio.to_thread(download, directory)
    except GeoNamesError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return await asyncio.to_thread(_geonames, state)
