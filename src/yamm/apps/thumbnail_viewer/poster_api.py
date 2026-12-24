"""Choose the poster frame of a catalog video by hand (``/api/catalog/images/{id}/poster``).

The lightbox sets the frame it shows as the video's poster, or gives the choice back to
:func:`yamm.shared.video.poster_frame`. The second is stored for every catalog image of
the file (``poster_time``); the thumbnails are dropped and drawn again, and the
embeddings read from the old frame are forgotten and encoded again by the analysis.
Files are not touched, so file protection does not refuse it.
"""

import asyncio

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from yamm.apps.thumbnail_viewer.catalog import get_image
from yamm.apps.thumbnail_viewer.deps import SessionDep, StateDep
from yamm.apps.thumbnail_viewer.manage_api import queue_analysis
from yamm.apps.thumbnail_viewer.models import MEDIA_VIDEO, CatalogImage
from yamm.apps.thumbnail_viewer.posters import forget_poster_embeddings
from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_thumbnails

router = APIRouter(prefix="/api/catalog/images", tags=["poster"])


class PosterIn(BaseModel):
    """The poster frame of a video: its second, ``None`` to let YAMM choose it."""

    seconds: float | None = Field(default=None, ge=0)


class PosterOut(BaseModel):
    """The poster frame chosen by hand (``None``: chosen by YAMM)."""

    poster_time: float | None


@router.put("/{image_id}/poster")
async def set_poster(
    image_id: int, body: PosterIn, state: StateDep, session: SessionDep
) -> PosterOut:
    """Make the frame at ``seconds`` the video's poster (``None``: choose it again)."""
    image = await get_image(session, image_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
    if image.media_type != MEDIA_VIDEO:
        raise HTTPException(status.HTTP_409_CONFLICT, "not a video")
    seconds = body.seconds
    if seconds is not None and image.duration is not None and seconds > image.duration:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"the video is only {image.duration:.1f} s long",
        )
    path = image.path
    rows = list(await session.scalars(select(CatalogImage).where(CatalogImage.path == path)))
    for row in rows:
        row.poster_time = seconds
    ids = [row.id for row in rows]
    await forget_poster_embeddings(session, [path], ids)
    await session.commit()
    await asyncio.to_thread(drop_thumbnails, state.settings.cache_dir, state.catalog.database, ids)
    queue_analysis(state)
    return PosterOut(poster_time=seconds)
