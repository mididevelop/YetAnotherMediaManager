"""Videos from catalog images (``/api/image-video``, ``specs/bildvideo.md``).

``POST /preview`` tells what a selection gives (images, frames, length, skipped images);
``POST /`` writes the video as a job on the queue "Bildvideos". Every image becomes one
frame (image sequence). The result is a new catalog video next to the first image
(``<name>_video.mp4``; below the upscaler's output folder when the catalog protects its
files), with the tags, rating, colour labels and texts of the first image if wished. The
images stay as they are.
"""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final

from fastapi import APIRouter, HTTPException, status
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import collate, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.folder_import import import_folder
from yamm.apps.thumbnail_viewer.manage_api import queue_analysis
from yamm.apps.thumbnail_viewer.models import MEDIA_IMAGE, MEDIA_VIDEO, CatalogImage
from yamm.apps.thumbnail_viewer.new_media import (
    NewMediaError,
    free_target,
    inherit,
    new_image_id,
    target_folder,
)
from yamm.apps.thumbnail_viewer.thumbnail_cache import image_thumbnail
from yamm.shared.files import needs_rendering
from yamm.shared.image_video import (
    HOLD_FPS,
    MAX_FPS,
    MAX_REPEAT,
    MAX_SECONDS_PER_IMAGE,
    MIN_FPS,
    Loader,
    SequenceResult,
    SequenceSpec,
    VideoSize,
    encode_sequence,
    frame_order,
    hold_frames,
    load_image,
    video_size,
)
from yamm.shared.jobs import CancelToken, Job, JobStatus
from yamm.shared.thumbnails import DISPLAY_SIZE
from yamm.shared.video import VIDEO_MISSING, VideoError, video_installed

router = APIRouter(prefix="/api/image-video", tags=["image-video"])

#: job kind of a video made from images
IMAGEVIDEO: Final = "imagevideo"
#: most images of one video
MAX_IMAGES: Final = 10_000
#: most frames of one video (10 min at 60 fps)
MAX_FRAMES: Final = 36_000
#: names of unreadable images a job reports at most
MAX_UNREADABLE: Final = 50
#: most images the dialog lets you sort by hand (the preview lists their order)
MAX_MANUAL: Final = 200

_NATURAL_NAME = collate(CatalogImage.filename, "yamm_natural")


class VideoMode(StrEnum):
    """What a video shows: every image as one frame (a slideshow follows later)."""

    SEQUENCE = "sequence"


class FrameOrder(StrEnum):
    """The order of the images in the video."""

    GRID = "grid"  # as the ids came (the grid's order)
    NAME = "name"  # folder, then file name with numbers compared as numbers
    DATE = "date"  # taken, then like ``name``
    MANUAL = "manual"  # as the ids came, sorted by hand in the dialog


class ImageVideoIn(BaseModel):
    """The images of a video and how it is made."""

    image_ids: list[int] = Field(min_length=1, max_length=MAX_IMAGES)
    mode: VideoMode = VideoMode.SEQUENCE
    fps: int = Field(4, ge=MIN_FPS, le=MAX_FPS)
    #: instead of ``fps``: how long every image stands, in half seconds (images are held
    #: for several equal frames at :data:`HOLD_FPS`)
    seconds_per_image: Annotated[
        float | None, Field(ge=1 / HOLD_FPS, le=MAX_SECONDS_PER_IMAGE, multiple_of=0.5)
    ] = None
    repeat: int = Field(1, ge=1, le=MAX_REPEAT)
    pingpong: bool = False
    order: FrameOrder = FrameOrder.NAME
    reverse: bool = False
    size: VideoSize = VideoSize.FIRST
    #: name of the new file without extension; empty: ``<first>_video``
    name: Annotated[str | None, Field(pattern=r"^[^/\\\x00]{1,200}$")] = None
    #: give the video the fields and tags of the first image
    inherit: bool = True

    @property
    def rate(self) -> int:
        """Return the frame rate of the video."""
        return self.fps if self.seconds_per_image is None else HOLD_FPS

    @property
    def hold(self) -> int:
        """Return how many equal frames every image gets."""
        return 1 if self.seconds_per_image is None else hold_frames(self.seconds_per_image)


class SkippedOut(BaseModel):
    """Chosen images that do not go into the video."""

    rejected: int = 0
    videos: int = 0
    pdfs: int = 0
    missing: int = 0
    #: removed from the catalog in the meantime
    unknown: int = 0


class FirstImageOut(BaseModel):
    """The first image of the video (to check the order)."""

    id: int
    filename: str


class ImageVideoPreviewOut(BaseModel):
    """What a video of the chosen images would be."""

    images: int
    frames: int
    seconds: float
    skipped: SkippedOut
    first: FirstImageOut | None
    #: the usable images in the video's order (only up to :data:`MAX_MANUAL` images,
    #: where the dialog offers sorting them by hand; else empty)
    ids: list[int] = Field(default_factory=list)


class ImageVideoJobOut(BaseModel):
    """State of a video job."""

    id: str
    status: JobStatus
    progress: float = 0.0
    error: str | None = None
    #: the new catalog video once the job is done
    image_id: int | None = None
    filename: str | None = None


@dataclass(frozen=True, slots=True)
class Source:
    """A catalog image going into a video (read before the job, no ORM object)."""

    id: int
    path: Path
    filename: str
    companion: Path | None


@dataclass(slots=True)
class ImageVideoProgress:
    """Live state of one video job (``done``/``total`` frames, as ``/api/jobs`` reads them)."""

    total: int
    done: int = 0
    current: str | None = None
    phase: str = "encode"


async def _sources(
    session: AsyncSession, ids: list[int], order: FrameOrder, reverse: bool
) -> tuple[list[Source], SkippedOut]:
    """Return the usable images of ``ids`` in the video's order and what was left out."""
    ids = list(dict.fromkeys(ids))
    stmt = select(CatalogImage).where(CatalogImage.id.in_(ids))
    if order is FrameOrder.NAME:
        stmt = stmt.order_by(CatalogImage.folder, _NATURAL_NAME, CatalogImage.id)
    elif order is FrameOrder.DATE:
        stmt = stmt.order_by(
            CatalogImage.taken_at.asc().nulls_last(),
            CatalogImage.folder,
            _NATURAL_NAME,
            CatalogImage.id,
        )
    rows = list((await session.scalars(stmt)).all())
    if order in {FrameOrder.GRID, FrameOrder.MANUAL}:
        position = {image_id: index for index, image_id in enumerate(ids)}
        rows.sort(key=lambda image: position[image.id])
    skipped = SkippedOut(unknown=len(ids) - len(rows))
    sources: list[Source] = []
    for image in rows:
        if image.rejected:
            skipped.rejected += 1
        elif image.media_type == MEDIA_VIDEO:
            skipped.videos += 1
        elif image.media_type != MEDIA_IMAGE:  # PDFs
            skipped.pdfs += 1
        elif image.missing:
            skipped.missing += 1
        else:
            companion = Path(image.companion_path) if image.companion_path else None
            sources.append(Source(image.id, Path(image.path), image.filename, companion))
    if reverse:
        sources.reverse()
    return sources, skipped


def _frames(count: int, body: ImageVideoIn) -> list[int]:
    """Return the frame order of ``count`` images or raise 422 above :data:`MAX_FRAMES`."""
    order = frame_order(count, body.repeat, pingpong=body.pingpong, hold=body.hold)
    if len(order) > MAX_FRAMES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{len(order)} Frames sind zu viele für ein Video (höchstens {MAX_FRAMES}), "
            "bitte weniger Bilder, Wiederholungen oder Sekunden pro Bild wählen",
        )
    return order


@router.get("")
async def image_video_status() -> dict[str, bool]:
    """Tell whether videos can be made here (the ``video`` extra is installed)."""
    return {"available": video_installed()}


@router.post("/preview")
async def preview(body: ImageVideoIn, session: SessionDep) -> ImageVideoPreviewOut:
    """Tell how many images and frames a video of the chosen images has, and how long it runs."""
    sources, skipped = await _sources(session, body.image_ids, body.order, body.reverse)
    frames = len(_frames(len(sources), body)) if sources else 0
    first = FirstImageOut(id=sources[0].id, filename=sources[0].filename) if sources else None
    return ImageVideoPreviewOut(
        images=len(sources),
        frames=frames,
        seconds=frames / body.rate,
        skipped=skipped,
        first=first,
        ids=[s.id for s in sources] if len(sources) <= MAX_MANUAL else [],
    )


def _loader(state: AppState, sources: list[Source]) -> Loader:
    """Return a loader that reads PSD, TIFF and RAW images through their display copy."""
    by_path = {source.path: source for source in sources}
    cache, database = state.settings.cache_dir, state.catalog.database

    def load(path: Path) -> Image.Image:
        source = by_path[path]
        if needs_rendering(path):
            copy = image_thumbnail(path, cache, database, source.id, DISPLAY_SIZE, source.companion)
            path = copy.path
        return load_image(path)

    return load


def _encode(
    state: AppState,
    sources: list[Source],
    order: list[int],
    body: ImageVideoIn,
    target: Path,
    progress: ImageVideoProgress,
    token: CancelToken,
) -> SequenceResult:
    """Find the video size from the first readable image and encode (blocking)."""
    load = _loader(state, sources)
    first = None
    for source in sources:
        token.check()
        try:
            first = load(source.path)
            break
        except OSError, ValueError:
            continue
    if first is None:
        raise VideoError("Keines der Bilder lässt sich lesen")
    spec = SequenceSpec(
        [sources[i].path for i in order], body.rate, video_size(first.size, body.size), load
    )

    def advance(done: int, name: str) -> None:
        progress.done, progress.current = done, name

    return encode_sequence(spec, target, advance, token.check)


def _work(
    state: AppState,
    sources: list[Source],
    order: list[int],
    body: ImageVideoIn,
    target: Path,
    progress: ImageVideoProgress,
    token: CancelToken,
):  # noqa: ANN202
    factory: async_sessionmaker[AsyncSession] = state.session_factory

    async def work() -> dict[str, object]:
        result = await asyncio.to_thread(
            _encode, state, sources, order, body, target, progress, token
        )
        progress.phase, progress.current = "import", target.name
        await import_folder(factory, target.parent, files=[target])
        if body.inherit:
            image_id = await inherit(factory, sources[0].id, target)
        else:
            image_id = await new_image_id(factory, target)
        queue_analysis(state)
        return {
            "image_id": image_id,
            "filename": target.name,
            "frames": result.frames,
            "seconds": result.seconds,
            "unreadable": result.unreadable[:MAX_UNREADABLE],
        }

    return work


def _job_out(job: Job) -> ImageVideoJobOut:
    progress = job.progress if isinstance(job.progress, ImageVideoProgress) else None
    fraction = progress.done / progress.total if progress and progress.total else 0.0
    result = job.result if isinstance(job.result, dict) else {}
    return ImageVideoJobOut(
        id=job.id,
        status=job.status,
        progress=1.0 if job.status is JobStatus.DONE else fraction,
        error=job.error,
        image_id=result.get("image_id"),
        filename=result.get("filename"),
    )


def _find(state: AppState, job_id: str) -> Job:
    job = next((j for j in state.imagevideo_jobs.list() if j.id == job_id), None)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return job


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start(body: ImageVideoIn, state: StateDep, session: SessionDep) -> ImageVideoJobOut:
    """Make a video of the chosen images, one frame each (background job)."""
    if not video_installed():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, VIDEO_MISSING)
    sources, _skipped = await _sources(session, body.image_ids, body.order, body.reverse)
    if not sources:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Keine Bilder für ein Video")
    order = _frames(len(sources), body)
    first = sources[0].path
    try:
        target = free_target(
            target_folder(state, first), body.name or f"{first.stem}_video", ".mp4"
        )
    except NewMediaError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
    progress, token = ImageVideoProgress(total=len(order)), CancelToken()
    job = state.imagevideo_jobs.submit(
        IMAGEVIDEO,
        {"images": len(sources), "frames": len(order), "fps": body.rate, "target": str(target)},
        _work(state, sources, order, body, target, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return _job_out(job)


@router.get("/{job_id}")
async def get_job(job_id: str, state: StateDep) -> ImageVideoJobOut:
    """Return the state of a video job."""
    return _job_out(_find(state, job_id))


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: str, state: StateDep) -> ImageVideoJobOut:
    """Stop a video job (no partial file stays)."""
    job = _find(state, job_id)
    state.imagevideo_jobs.cancel(job_id)
    return _job_out(job)
