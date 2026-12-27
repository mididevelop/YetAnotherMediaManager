"""Videos from catalog images (``/api/image-video``, ``specs/bildvideo.md``).

``POST /preview`` tells what a selection gives (images, frames, length, skipped images);
``POST /`` writes the video as a job on the queue "Bildvideos". An image sequence shows
every image for one frame (or held for some seconds); a slideshow shows every image for
whole seconds at 25 or 30 fps, in a fixed size on a 16:9 screen. The result is a new
catalog video next to the first image (``<name>_video.mp4``; below the upscaler's output
folder when the catalog protects its files), with the tags, rating, colour labels and
texts of the first image if wished. The images stay as they are.
"""

import asyncio
import importlib.util
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final, Self

from fastapi import APIRouter, HTTPException, status
from PIL import Image
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import collate, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.semantic_search.models import ImageClipEmbedding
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
    FADE_FPS,
    MAX_FADE_SECONDS,
    MAX_FLOW_IMAGES,
    MAX_FPS,
    MAX_REPEAT,
    MAX_SECONDS_PER_IMAGE,
    MIN_FADE_SECONDS,
    MIN_FPS,
    MIN_SECONDS_PER_IMAGE,
    MIN_SLIDESHOW_FADE_SECONDS,
    SLIDESHOW_FPS,
    FitMode,
    Loader,
    SequenceResult,
    SequenceSpec,
    VideoSize,
    cut_fps,
    encode_sequence,
    fade_frames,
    flow_order,
    frame_order,
    hold_frames,
    load_image,
    screen_size,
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
#: most frames of one video (about 100 min at the fade rate of 30 fps)
MAX_FRAMES: Final = 180_000
#: names of unreadable images a job reports at most
MAX_UNREADABLE: Final = 50
#: most images the dialog lets you sort by hand (the preview lists their order)
MAX_MANUAL: Final = 200

_NATURAL_NAME = collate(CatalogImage.filename, "yamm_natural")


class VideoMode(StrEnum):
    """What a video shows."""

    SEQUENCE = "sequence"  # every image as one frame (or held for ``seconds_per_image``)
    SLIDESHOW = "slideshow"  # every image for whole seconds, at 25 or 30 fps


class FrameOrder(StrEnum):
    """The order of the images in the video."""

    GRID = "grid"  # as the ids came (the grid's order)
    NAME = "name"  # folder, then file name with numbers compared as numbers
    DATE = "date"  # taken, then like ``name``
    MANUAL = "manual"  # as the ids came, sorted by hand in the dialog
    FLOW = "flow"  # alike images next to each other (image vectors), from the first by name


class Transition(StrEnum):
    """How one image goes over into the next (with seconds per image only)."""

    CUT = "cut"
    FADE = "fade"


class ImageVideoIn(BaseModel):
    """The images of a video and how it is made."""

    image_ids: list[int] = Field(min_length=1, max_length=MAX_IMAGES)
    mode: VideoMode = VideoMode.SEQUENCE
    #: a slideshow runs at 25 or 30 (its default) frames per second
    fps: int = Field(default=4, ge=MIN_FPS, le=MAX_FPS)
    #: how long every image stands. A sequence takes it instead of ``fps``, in tenths
    #: of a second (images are held for several equal frames, :func:`cut_fps`); a slideshow
    #: needs it, in whole seconds
    seconds_per_image: Annotated[
        float | None,
        Field(ge=MIN_SECONDS_PER_IMAGE, le=MAX_SECONDS_PER_IMAGE, multiple_of=0.1),
    ] = None
    repeat: int = Field(default=1, ge=1, le=MAX_REPEAT)
    pingpong: bool = False
    order: FrameOrder = FrameOrder.NAME
    reverse: bool = False
    #: a fixed size is the short edge: of the first image's shape in a sequence, of a 16:9
    #: screen in a slideshow
    size: VideoSize = VideoSize.FIRST
    #: how images of another shape than the video go into its frame
    fit: FitMode = FitMode.CONTAIN
    #: name of the new file without extension; empty: ``<first>_video``
    name: Annotated[str | None, Field(pattern=r"^[^/\\\x00]{1,200}$")] = None
    #: give the video the fields and tags of the first image
    inherit: bool = True
    #: cut or cross-fade between images (a fade needs ``seconds_per_image``)
    transition: Transition = Transition.CUT
    #: length of a cross-fade in seconds, at most half the time of an image
    fade_seconds: float = Field(default=0.6, ge=MIN_FADE_SECONDS, le=MAX_FADE_SECONDS)

    @model_validator(mode="after")
    def _slideshow_rate(self) -> Self:
        """Give a slideshow its frame rate and refuse one without whole seconds per image."""
        if self.mode is VideoMode.SLIDESHOW:
            if "fps" not in self.model_fields_set:
                self.fps = FADE_FPS
            if self.fps not in SLIDESHOW_FPS:
                raise ValueError("Eine Diashow läuft mit 25 oder 30 Bildern pro Sekunde")
            if self.seconds_per_image is None or self.seconds_per_image % 1:
                raise ValueError("Eine Diashow braucht ganze Sekunden pro Bild")
            if self.fade_seconds < MIN_SLIDESHOW_FADE_SECONDS:
                raise ValueError("Das Überblenden einer Diashow dauert mindestens 0,2 s")
        return self

    @model_validator(mode="after")
    def _fade_fits(self) -> Self:
        """Refuse a fade without seconds per image or longer than half an image's time."""
        if self.transition is Transition.FADE:
            if self.seconds_per_image is None:
                raise ValueError("Überblenden geht nur mit Sekunden pro Bild")
            if self.fade_seconds > self.seconds_per_image / 2:
                raise ValueError(
                    "Das Überblenden darf höchstens die halbe Zeit eines Bildes dauern"
                )
        return self

    @property
    def rate(self) -> int:
        """Return the frame rate of the video."""
        if self.seconds_per_image is None or self.mode is VideoMode.SLIDESHOW:
            return self.fps
        if self.transition is Transition.FADE:
            return FADE_FPS
        return cut_fps(self.seconds_per_image)

    @property
    def hold(self) -> int:
        """Return how many equal frames every image gets."""
        if self.seconds_per_image is None:
            return 1
        return hold_frames(self.seconds_per_image, self.rate)

    @property
    def fade(self) -> int:
        """Return the frames of every cross-fade (0: cuts)."""
        if self.transition is Transition.CUT:
            return 0
        return fade_frames(self.fade_seconds, self.hold, self.rate)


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
    #: ordered by similarity: images without image vectors (not analysed yet), at the end
    unordered: int = 0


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
) -> tuple[list[Source], SkippedOut, int]:
    """Return the usable images of ``ids`` in the video's order and what was left out.

    The third value counts the images an order by similarity could not place (no image
    vectors; they come last).
    """
    ids = list(dict.fromkeys(ids))
    stmt = select(CatalogImage).where(CatalogImage.id.in_(ids))
    if order in {FrameOrder.NAME, FrameOrder.FLOW}:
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
    unordered = 0
    if order is FrameOrder.FLOW:
        sources, unordered = await _flowing(session, sources)
    if reverse:
        sources.reverse()
    return sources, skipped, unordered


#: orders by similarity computed lately: (catalog, image ids by name, vectors there) ->
#: (ids in flowing order, images without vectors)
_FLOW_CACHE: OrderedDict[tuple[object, ...], tuple[list[int], int]] = OrderedDict()
_FLOW_CACHE_SIZE: Final = 16


def _cnn_query(sources: list[Source]):  # noqa: ANN202 - a SQLAlchemy select
    return select(ImageEmbedding.file_path, ImageEmbedding.embedding).where(
        ImageEmbedding.file_path.in_([str(source.path) for source in sources])
    )


def _clip_query(sources: list[Source]):  # noqa: ANN202 - a SQLAlchemy select
    return select(ImageClipEmbedding.image_id, ImageClipEmbedding.embedding).where(
        ImageClipEmbedding.image_id.in_([source.id for source in sources])
    )


async def _counts(session: AsyncSession, sources: list[Source]) -> tuple[int, int]:
    """Return how many of ``sources`` have CNN vectors and how many SigLIP vectors."""
    cnn = await session.scalar(select(func.count()).select_from(_cnn_query(sources).subquery()))
    clip = await session.scalar(select(func.count()).select_from(_clip_query(sources).subquery()))
    return cnn or 0, clip or 0


async def _vectors(
    session: AsyncSession, sources: list[Source], counts: tuple[int, int]
) -> dict[int, Sequence[float]]:
    """Return image vectors of ``sources`` by image id: CNN ones, else SigLIP ones.

    The kind that covers more of the images is taken (CNN on a tie: it compares the look,
    pose and colours rather than the content); the two are never mixed.
    """
    cnn, clip = counts
    if cnn >= clip:
        by_path = {str(source.path): source.id for source in sources}
        rows = (await session.execute(_cnn_query(sources))).all()
        return {by_path[path]: vector for path, vector in rows}
    return dict((await session.execute(_clip_query(sources))).all())


async def _flowing(session: AsyncSession, sources: list[Source]) -> tuple[list[Source], int]:
    """Order ``sources`` (by name) so that alike images follow each other.

    Images without vectors keep their order by name after the others. The result is kept
    for a few selections (until vectors are added), so changing other settings in the
    dialog does not compute it again.
    """
    if len(sources) > MAX_FLOW_IMAGES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Nach Ähnlichkeit lassen sich höchstens {MAX_FLOW_IMAGES} Bilder ordnen",
        )
    if importlib.util.find_spec("numpy") is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, VIDEO_MISSING)
    counts = await _counts(session, sources)
    # the catalog: a session is bound to an engine or (in tests) to a connection
    engine = getattr(session.bind, "engine", session.bind)
    key = (str(getattr(engine, "url", "")), tuple(s.id for s in sources), counts)
    if (cached := _FLOW_CACHE.get(key)) is None:
        vectors = await _vectors(session, sources, counts)
        placed = [s for s in sources if s.id in vectors]
        order = await asyncio.to_thread(flow_order, [vectors[s.id] for s in placed])
        ids = [placed[i].id for i in order] + [s.id for s in sources if s.id not in vectors]
        cached = (ids, len(sources) - len(placed))
        _FLOW_CACHE[key] = cached
        while len(_FLOW_CACHE) > _FLOW_CACHE_SIZE:
            _FLOW_CACHE.popitem(last=False)
    _FLOW_CACHE.move_to_end(key)
    by_id = {s.id: s for s in sources}
    return [by_id[i] for i in cached[0]], cached[1]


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
    sources, skipped, unordered = await _sources(session, body.image_ids, body.order, body.reverse)
    frames = len(_frames(len(sources), body)) if sources else 0
    first = FirstImageOut(id=sources[0].id, filename=sources[0].filename) if sources else None
    return ImageVideoPreviewOut(
        images=len(sources),
        frames=frames,
        seconds=frames / body.rate,
        skipped=skipped,
        first=first,
        ids=[s.id for s in sources] if len(sources) <= MAX_MANUAL else [],
        unordered=unordered,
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
    """Find the video size (from the first readable image) and encode (blocking)."""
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
    if body.mode is VideoMode.SLIDESHOW and body.size is not VideoSize.FIRST:
        size = screen_size(body.size)
    else:
        size = video_size(first.size, body.size)
    spec = SequenceSpec(
        [sources[i].path for i in order], body.rate, size, load, fade=body.fade, fit=body.fit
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
    """Make a video of the chosen images (background job)."""
    if not video_installed():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, VIDEO_MISSING)
    sources, _skipped, _unordered = await _sources(
        session, body.image_ids, body.order, body.reverse
    )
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
