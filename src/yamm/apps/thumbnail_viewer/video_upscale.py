"""Upscale catalog videos with Video2X (``/api/upscale/videos``, ``specs/videoskalierung.md``).

Only catalogs of type "KI-Bilder" and "Digital Art" offer it (``Feature.VIDEO_UPSCALE``):
videos from a phone or a camera are not upscaled. A video gets the long side ``<Upscaler>
VideoMaxSide`` (1280): Video2X upscales it by the smallest factor that gets there
(:func:`~yamm.apps.upscaler.video.video_target`), on the upscale agent or locally, into
a nearly lossless intermediate file; YAMM then encodes the browser-playable MP4 of the
exact size (:func:`~yamm.shared.video.encode_scaled`). The result ``<stem>_x<n>.mp4``
lies next to the original and the catalog video points to it, like an upscaled image
(:mod:`.upscaled`: original kept, restorable); with file protection it goes to
``<Upscaler> OutputDir`` and the catalog keeps the original.

Animated GIFs go the same way (they are catalog images, not videos): their frames become
a lossless intermediate video for Video2X, and the result is an animated WebP
``<stem>_x<n>.webp`` with the GIF's frame times, transparency and loop
(:mod:`yamm.shared.animation`).

Videos run on the queue "Hochskalieren" (one GPU), one after another; a job survives a
restart (unfinished videos start again).
"""

import asyncio
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    SessionDep,
    StateDep,
    require_feature,
)
from yamm.apps.thumbnail_viewer.models import DAMAGE_UNREADABLE, MEDIA_VIDEO, CatalogImage
from yamm.apps.thumbnail_viewer.upscaled import carry_embeddings, switch_to_upscaled
from yamm.apps.upscaler.batch import ItemStatus
from yamm.apps.upscaler.runner import UpscaleError
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.apps.upscaler.store import record_upscale
from yamm.apps.upscaler.video import FACTORS, VideoTarget, video_target
from yamm.shared.animation import encode_webp, gif_to_video, is_animated_gif
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.jobs import CancelToken, Job, JobCancelledError, Resumer, Work
from yamm.shared.logging import get_logger
from yamm.shared.video import (
    CheckFn,
    VideoError,
    encode_scaled,
    probe,
    video_installed,
    without_reordering,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/upscale/videos", tags=["upscale"])

#: job kind on the upscale queue
VIDEO_UPSCALE = "video_upscale"
#: share of a video's progress that Video2X takes (the rest is YAMM's final encoding)
_AI_SHARE = 0.9


class VideoUpscaleOptionsOut(BaseModel):
    """Whether this catalog offers upscaling videos and whether Video2X can run."""

    offered: bool
    available: bool
    reason: str | None
    model: str | None
    #: the default long side of an upscaled video
    max_side: int
    #: the long sides offered, largest (the default) first
    sides: list[int]
    #: results lie next to the original (no file protection)
    beside_source: bool


class VideoUpscaleRequest(BaseModel):
    """Catalog videos to upscale."""

    image_ids: list[int] = Field(min_length=1, max_length=1000)
    #: long side of the results, one of the offered ``sides`` (``None``: the default)
    max_side: int | None = None
    #: upscale again although the result exists already
    overwrite: bool = False


@dataclass(slots=True)
class VideoItem:
    """One video of a job and what happened to it."""

    image_id: int
    #: the original (also of a video that shows an upscaled file already)
    source: str
    output: str
    width: int
    height: int
    #: the AI factor and the final size (``0`` for skipped videos)
    factor: int = 0
    target_width: int = 0
    target_height: int = 0
    status: ItemStatus = ItemStatus.PENDING
    error: str | None = None
    #: the catalog video switches to the result (no file protection)
    switch_catalog: bool = False
    #: an animated GIF (becomes an animated WebP)
    animated: bool = False


@dataclass(slots=True)
class VideoUpscaleProgress:
    """Live state of a job (read by the job overview: ``done`` of ``total``)."""

    videos: list[VideoItem] = field(default_factory=list)
    total: int = 0
    done: int = 0
    fraction: float = 0.0
    current: str | None = None
    #: ``video2x`` (AI) or ``encode`` (final MP4)
    phase: str | None = None

    def update(self, share: float = 0.0) -> None:
        """Recount the finished videos; ``share`` is how far the current one is."""
        self.total = len(self.videos)
        self.done = sum(v.status not in _ACTIVE for v in self.videos)
        self.fraction = (self.done + share) / self.total if self.total else 1.0


_ACTIVE = frozenset({ItemStatus.PENDING, ItemStatus.RUNNING})


class VideoItemOut(BaseModel):
    """One video of a job."""

    image_id: int
    source: str
    output: str
    width: int
    height: int
    factor: int
    target_width: int
    target_height: int
    status: str
    error: str | None
    animated: bool = False


class VideoUpscaleJobOut(BaseModel):
    """A video upscale job."""

    id: str
    status: str
    error: str | None
    total: int
    done: int
    fraction: float
    current: str | None
    phase: str | None
    videos: list[VideoItemOut]


def job_out(job: Job) -> VideoUpscaleJobOut:
    """Convert a job (live or restored)."""
    progress = job.snapshot()[0] or {}
    return VideoUpscaleJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        total=int(progress.get("total", 0)),
        done=int(progress.get("done", 0)),
        fraction=float(progress.get("fraction", 0.0)),
        current=progress.get("current"),
        phase=progress.get("phase"),
        videos=[VideoItemOut(**v) for v in progress.get("videos", [])],
    )


def output_path(
    source: Path,
    factor: int,
    output_dir: Path | None,
    *,
    animated: bool = False,
    side: int | None = None,
) -> Path:
    """Return ``<stem>_x<factor>.mp4`` next to ``source`` (or in ``output_dir``).

    An animated GIF becomes ``<stem>_x<factor>.webp``. A result brought to another long
    side than the default one names it: ``<stem>_x<factor>_<side>.mp4``.
    """
    mark = f"_{side}" if side is not None else ""
    name = f"{source.stem}_x{factor}{mark}.{'webp' if animated else 'mp4'}"
    return (output_dir / name) if output_dir is not None else source.with_name(name)


def plan_item(
    item: VideoItem, target: VideoTarget | None, output: Path, current: str, overwrite: bool
) -> None:
    """Decide what happens to ``item`` (skipped, or what it becomes; blocking)."""
    if target is None:
        item.status, item.error = ItemStatus.SKIPPED, f"schon {item.width} × {item.height}"
        return
    item.factor, item.target_width, item.target_height = (
        target.factor,
        target.width,
        target.height,
    )
    item.output = str(output)
    if current == item.output and not overwrite:
        item.status, item.error = ItemStatus.SKIPPED, "schon hochskaliert"
    elif output.exists() and not overwrite:
        item.status, item.error = ItemStatus.SKIPPED, f"{output.name} gibt es schon"


def chosen_side(settings: UpscalerSettings, wanted: int | None) -> int:
    """Return the long side a job brings its videos to; 422 for one not offered."""
    if wanted is None:
        return settings.video_max_side
    if wanted not in settings.video_sides:
        offered = " oder ".join(str(s) for s in settings.video_sides)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Videos werden auf {offered} Pixel hochskaliert, nicht auf {wanted}",
        )
    return wanted


async def _plan(
    state: AppState, session: AsyncSession, body: VideoUpscaleRequest
) -> VideoUpscaleProgress:
    """Resolve the videos and animated GIFs of ``body``.

    Answers 404 for unknown ids, 422 for other or unreadable files.
    """
    rows = list(
        await session.scalars(select(CatalogImage).where(CatalogImage.id.in_(body.image_ids)))
    )
    by_id = {row.id: row for row in rows}
    if missing := sorted(set(body.image_ids) - set(by_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown images: {missing}")
    animated = {
        row.id
        for row in rows
        if row.media_type != MEDIA_VIDEO
        and await asyncio.to_thread(is_animated_gif, Path(row.original_path or row.path))
    }
    if others := sorted(
        r.filename for r in rows if r.media_type != MEDIA_VIDEO and r.id not in animated
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Nur Videos und animierte GIFs, bitte abwählen: {', '.join(others)}",
        )
    if unreadable := sorted(r.filename for r in rows if r.file_damage == DAMAGE_UNREADABLE):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Datei nicht lesbar, bitte abwählen: {', '.join(unreadable)}",
        )
    settings = state.settings.upscaler
    max_side = chosen_side(settings, body.max_side)
    protect = state.catalog.protect_files
    progress, seen = VideoUpscaleProgress(), set[str]()
    for image_id in body.image_ids:
        row = by_id[image_id]
        source = row.original_path or row.path
        if source in seen:
            continue
        seen.add(source)
        width, height = (
            (row.original_width, row.original_height)
            if row.original_path
            else (row.width, row.height)
        )
        if not width or not height:
            try:
                meta = await asyncio.to_thread(probe, Path(source))
            except VideoError as exc:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, f"{row.filename}: {exc}"
                ) from exc
            width, height = meta.width or 0, meta.height or 0
        gif = image_id in animated
        item = VideoItem(
            image_id, source, "", width, height, switch_catalog=not protect, animated=gif
        )
        target = video_target(width, height, max_side) if width and height else None
        factor = target.factor if target else FACTORS[0]
        output = output_path(
            Path(source),
            factor,
            settings.output_dir if protect else None,
            animated=gif,
            side=max_side if max_side != settings.video_max_side else None,
        )
        await asyncio.to_thread(plan_item, item, target, output, row.path, body.overwrite)
        progress.videos.append(item)
    progress.update()
    return progress


def _complete_for_video2x(source: Path, prepared: Path, check: CheckFn) -> Path:
    """Return the file to hand to Video2X so that it keeps every frame (blocking).

    ``source`` itself when no frames are reordered, or when it cannot be prepared (losing
    the last frames is better than no result).
    """
    try:
        return prepared if without_reordering(source, prepared, check) else source
    except VideoError as exc:
        log.warning("%s goes to video2x as it is, its last frames may miss: %s", source, exc)
        return source


def _upscale_one(
    settings: UpscalerSettings,
    item: VideoItem,
    progress: VideoUpscaleProgress,
    cancelled: threading.Event,
) -> None:
    """Upscale one video into its output (blocking): Video2X, then the final MP4.

    A video with reordered frames is encoded anew for Video2X, which would lose its last
    frames (:func:`~yamm.shared.video.without_reordering`). An animated GIF goes to
    Video2X as a lossless video of its frames and comes back as an animated WebP.
    """
    output = Path(item.output)
    partial = output.with_name(output.name + ".part")

    def ai(fraction: float) -> None:
        progress.phase = "video2x"
        progress.update(fraction * _AI_SHARE)

    def encoded(fraction: float) -> None:
        progress.phase = "encode"
        progress.update(_AI_SHARE + fraction * (1 - _AI_SHARE))

    def check() -> None:
        if cancelled.is_set():
            raise JobCancelledError("cancelled")

    with tempfile.TemporaryDirectory(prefix="yamm-video-") as work:
        source = Path(item.source)
        upscaled = Path(work) / "upscaled.mkv"
        if item.animated:
            frames = Path(work) / f"{source.stem}.mkv"
            gif_to_video(source, frames, check)
            settings.run_video(frames, upscaled, item.factor, ai, cancelled)
        else:
            video = _complete_for_video2x(source, Path(work) / f"{source.stem}.mkv", check)
            settings.run_video(video, upscaled, item.factor, ai, cancelled)
        check()
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            size = (item.target_width, item.target_height)
            if item.animated:
                encode_webp(upscaled, source, partial, size, encoded, check)
            else:
                encode_scaled(upscaled, partial, size, encoded, check)
            partial.replace(output)
        finally:
            partial.unlink(missing_ok=True)


async def _finish(state: AppState, item: VideoItem) -> None:
    """Record the result and point the catalog video to it."""
    source, output = Path(item.source), Path(item.output)
    settings = state.settings.upscaler
    model = settings.video_command(Path(), Path(), FACTORS[0]).model
    async with state.session_factory() as session:
        await record_upscale(session, source, output, f"video2x:{model}", item.factor)
        await session.commit()
        carried = False
        if item.switch_catalog:
            await switch_to_upscaled(session, source, output, state.settings.trash_dir)
            carried = await carry_embeddings(session, source, output)
    if item.switch_catalog and not carried:
        from yamm.apps.thumbnail_viewer.manage_api import queue_analysis  # noqa: PLC0415

        queue_analysis(state)


@dataclass(slots=True)
class VideoCancelToken(CancelToken):
    """A cancel token that also stops Video2X and the encoding in their worker thread."""

    event: threading.Event = field(default_factory=threading.Event)

    def cancel(self) -> None:
        """Ask the job to stop, also its running video."""
        CancelToken.cancel(self)
        self.event.set()


def _work(state: AppState, progress: VideoUpscaleProgress, token: VideoCancelToken) -> Work:
    """Return the job's work: every pending video, one after another."""
    settings = state.settings.upscaler
    cancelled = token.event

    async def run() -> dict[str, int]:
        for item in progress.videos:
            if item.status is not ItemStatus.PENDING:
                continue
            item.status, progress.current = ItemStatus.RUNNING, item.source
            progress.update()
            try:
                await asyncio.to_thread(_upscale_one, settings, item, progress, cancelled)
                await _finish(state, item)
            except (UpscaleError, VideoError, OSError) as exc:
                if cancelled.is_set():
                    item.status = ItemStatus.PENDING
                    raise JobCancelledError("cancelled") from exc
                item.status, item.error = ItemStatus.FAILED, str(exc)
                log.warning("upscaling video %s failed: %s", item.source, exc)
            except JobCancelledError:
                item.status = ItemStatus.PENDING
                raise
            else:
                item.status = ItemStatus.DONE
            finally:
                progress.current, progress.phase = None, None
                progress.update()
        return {
            str(state_): sum(v.status is state_ for v in progress.videos)
            for state_ in (ItemStatus.DONE, ItemStatus.SKIPPED, ItemStatus.FAILED)
        }

    return run


def _resume(state: AppState, job: Job) -> Work:
    """Continue an interrupted job: unfinished videos start again."""
    stored = job.progress or {}
    progress = VideoUpscaleProgress()
    for raw in stored.get("videos", []):
        item = VideoItem(**{**raw, "status": ItemStatus(raw["status"])})
        if item.status is ItemStatus.RUNNING:
            item.status = ItemStatus.PENDING
        progress.videos.append(item)
    progress.update()
    token = VideoCancelToken()
    job.progress, job.cancel_token = progress, token
    return _work(state, progress, token)


def resumers(state: AppState) -> dict[str, Resumer]:
    """Resumers of video jobs on the upscale queue (see :meth:`JobRunner.restore`)."""
    return {VIDEO_UPSCALE: lambda job: _resume(state, job)}


def _options(state: AppState) -> VideoUpscaleOptionsOut:
    """Ask the agent (or the local binary) whether Video2X can run (blocking)."""
    settings = state.settings.upscaler
    offered = has_feature(state.catalog, Feature.VIDEO_UPSCALE)
    reason: str | None = None
    model: str | None = settings.video_command(Path(), Path(), FACTORS[0]).model
    if not video_installed():
        reason = "PyAV fehlt (uv sync --extra video)"
    elif (agent := settings.agent) is not None:
        try:
            video = agent.status().get("video")
        except UpscaleError as exc:
            video, reason = None, str(exc)
        if reason is None and not isinstance(video, dict):
            reason = "Der Upscale-Agent ist zu alt für Videos: bitte aktualisieren"
        elif isinstance(video, dict):
            reason = None if video.get("available") else str(video.get("reason"))
            model = str(video.get("model") or model)
    else:
        reason = settings.video_problem()
    return VideoUpscaleOptionsOut(
        offered=offered,
        available=offered and reason is None,
        reason=reason,
        model=model,
        max_side=settings.video_max_side,
        sides=list(settings.video_sides),
        beside_source=not state.catalog.protect_files,
    )


@router.get("/options")
async def video_upscale_options(state: StateDep) -> VideoUpscaleOptionsOut:
    """Return whether videos of this catalog can be upscaled, and the target size."""
    return await asyncio.to_thread(_options, state)


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_feature(Feature.VIDEO_UPSCALE))],
)
async def start_video_upscale(
    body: VideoUpscaleRequest, state: StateDep, session: SessionDep
) -> VideoUpscaleJobOut:
    """Queue catalog videos for upscaling (videos already that large are skipped)."""
    if not video_installed():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "PyAV fehlt (video extra)")
    progress = await _plan(state, session, body)
    token = VideoCancelToken()
    job = state.upscale_jobs.submit(
        VIDEO_UPSCALE,
        {
            "videos": len(progress.videos),
            "max_side": chosen_side(state.settings.upscaler, body.max_side),
        },
        _work(state, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return job_out(job)


@router.get("/{job_id}")
async def video_upscale_job(job_id: str, state: StateDep) -> VideoUpscaleJobOut:
    """Return a video upscale job with the state of each video."""
    job = state.upscale_jobs.get(job_id)
    if job is None or job.kind != VIDEO_UPSCALE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return job_out(job)
