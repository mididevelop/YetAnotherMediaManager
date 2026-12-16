"""The artist overview (``/api/artists``, ``specs/artists.md``).

Every tag right below ``artist`` is a card with figures and a cover; the cover chosen by
hand and pinning are the only things stored. Catalogs without ``name_tags`` refuse it.
"""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from yamm.apps.name_tagger import artists as lib
from yamm.apps.thumbnail_viewer.deps import SessionDep, require_feature
from yamm.shared.catalog_profile import Feature

router = APIRouter(
    prefix="/api/artists",
    tags=["artists"],
    dependencies=[Depends(require_feature(Feature.NAME_TAGS))],
)


class ArtistOut(BaseModel):
    """One card of the overview."""

    tag_id: int
    tag_path: str
    label: str
    spellings: list[str]
    named: bool
    images: int
    videos: int
    rated: int
    rejected: int
    avg_rating: float | None
    last_imported: datetime | None
    cover_id: int | None
    cover_chosen: bool
    pinned_at: datetime | None
    folder: str | None


class ArtistsOut(BaseModel):
    """All artists and the number of artist names waiting for approval."""

    artists: list[ArtistOut]
    proposed: int


class ArtistChange(BaseModel):
    """A new cover (``null``: back to the one by default) and/or pinning.

    Fields left out stay as they are.
    """

    cover_id: int | None = None
    pinned: bool | None = None


@contextmanager
def _artist_errors() -> Generator[None]:
    try:
        yield
    except lib.UnknownArtist as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except lib.ArtistError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("")
async def artists(session: SessionDep) -> ArtistsOut:
    """List every artist with its figures, cover and pinning (sorted by name)."""
    found = await lib.overview(session)
    return ArtistsOut(
        artists=[ArtistOut(**asdict(a)) for a in found.artists], proposed=found.proposed
    )


@router.patch("/{tag_id}")
async def change(tag_id: int, body: ArtistChange, session: SessionDep) -> ArtistOut:
    """Choose or reset the cover of an artist and/or pin or unpin it."""
    given = body.model_fields_set
    with _artist_errors():
        artist = await lib.change(
            session,
            tag_id,
            cover_id=body.cover_id,
            reset_cover="cover_id" in given and body.cover_id is None,
            pinned=body.pinned,
        )
    return ArtistOut(**asdict(artist))


@router.get("/{tag_id}/covers")
async def covers(
    tag_id: int,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=lib.MAX_COVERS)] = 60,
) -> list[int]:
    """Return the images a cover can be chosen from (ids, best rated and newest first)."""
    with _artist_errors():
        return await lib.covers(session, tag_id, limit)
