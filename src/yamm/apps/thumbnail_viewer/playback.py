"""Browser-playable copies of videos (``/api/catalog/images/{id}/playback``).

Browsers play H.264/AAC in MP4 and VP8/VP9 in WebM, not avi, wmv, flv, mpg or most mkv. A
button in the lightbox starts a job that repacks the streams (when the codecs fit) or
encodes H.264 and AAC, into ``<cache>/<database>/<id // 1000>/<id>_play.mp4`` next to the
thumbnails. The original stays as it is; the copy is valid while its modification time
equals the original's, and goes away with the image (see :mod:`.thumbnail_cache`).
"""

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from yamm.apps.thumbnail_viewer.catalog import get_image
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.models import MEDIA_VIDEO
from yamm.apps.thumbnail_viewer.thumbnail_cache import BUCKET, catalog_dir
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobStatus
from yamm.shared.video import (
    VIDEO_MISSING,
    PlaybackPlan,
    convert_for_playback,
    playback_plan,
    video_installed,
)

router = APIRouter(prefix="/api/catalog/images", tags=["playback"])

#: job kind of converting one video
PLAYBACK = "playback"

type PlaybackState = Literal["none", "queued", "running", "ready", "failed"]


@dataclass(slots=True)
class PlaybackProgress:
    """Live state of one conversion."""

    plan: str | None = None
    fraction: float = 0.0


class PlaybackOut(BaseModel):
    """Whether a video has a browser-playable copy, or how far its making is."""

    state: PlaybackState
    #: ``native``: the file is fine for browsers (then the browser lacks the codec itself)
    plan: str | None = None
    progress: float = 0.0
    error: str | None = None
    job_id: str | None = None
    url: str | None = None


def playback_path(cache_dir: Path, database: str, image_id: int) -> Path:
    """Return where the playable copy of a catalog video lives."""
    return catalog_dir(cache_dir, database) / str(image_id // BUCKET) / f"{image_id}_play.mp4"


def playback_ready(copy: Path, source: Path) -> bool:
    """Whether ``copy`` exists and was made from the current state of ``source``."""
    try:
        return copy.stat().st_mtime_ns == source.stat().st_mtime_ns
    except OSError:
        return False


def _job_of(state: AppState, image_id: int) -> Job | None:
    return next(
        (j for j in state.playback_jobs.list() if j.params.get("image_id") == image_id), None
    )


def _out(state: AppState, image_id: int, source: Path) -> PlaybackOut:
    copy = playback_path(state.settings.cache_dir, state.catalog.database, image_id)
    job = _job_of(state, image_id)
    progress = job.progress if job and isinstance(job.progress, PlaybackProgress) else None
    plan = progress.plan if progress else None
    if playback_ready(copy, source):
        return PlaybackOut(
            state="ready",
            plan=plan,
            progress=1.0,
            url=f"/api/catalog/images/{image_id}/playback/file",
        )
    if job is None:
        return PlaybackOut(state="none")
    fraction = progress.fraction if progress else 0.0
    if job.status in ACTIVE:
        running = job.status is JobStatus.RUNNING
        return PlaybackOut(
            state="running" if running else "queued",
            plan=plan,
            progress=fraction,
            job_id=job.id,
        )
    if job.status is JobStatus.FAILED:
        return PlaybackOut(state="failed", plan=plan, error=job.error, job_id=job.id)
    return PlaybackOut(state="none", plan=plan, job_id=job.id)


async def _video(state: AppState, session: SessionDep, image_id: int) -> Path:
    """Return the file of catalog video ``image_id`` or raise."""
    image = await get_image(session, image_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
    if image.media_type != MEDIA_VIDEO:
        raise HTTPException(status.HTTP_409_CONFLICT, "not a video")
    path = Path(image.path)
    if not await asyncio.to_thread(path.is_file):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"file missing: {path}")
    return path


def _work(source: Path, copy: Path, progress: PlaybackProgress, token: CancelToken):  # noqa: ANN202
    async def work() -> dict[str, str]:
        plan = await asyncio.to_thread(playback_plan, source)
        progress.plan = plan.value
        if plan is PlaybackPlan.NATIVE:
            return {"plan": plan.value}
        copy.parent.mkdir(parents=True, exist_ok=True)
        part = copy.with_name(copy.name + ".tmp")

        def convert() -> None:
            def set_fraction(value: float) -> None:
                progress.fraction = value

            convert_for_playback(source, part, plan, set_fraction, token.check)
            stat = source.stat()
            os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            part.replace(copy)

        try:
            await asyncio.to_thread(convert)
        finally:
            part.unlink(missing_ok=True)
        return {"plan": plan.value}

    return work


@router.get("/{image_id}/playback")
async def get_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Return the state of the browser-playable copy of a video."""
    return _out(state, image_id, await _video(state, session, image_id))


@router.post("/{image_id}/playback", status_code=status.HTTP_202_ACCEPTED)
async def start_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Make a browser-playable copy of a video in the background."""
    source = await _video(state, session, image_id)
    if not video_installed():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, VIDEO_MISSING)
    current = _out(state, image_id, source)
    if current.state in {"ready", "queued", "running"}:
        return current
    copy = playback_path(state.settings.cache_dir, state.catalog.database, image_id)
    progress, token = PlaybackProgress(), CancelToken()
    state.playback_jobs.submit(
        PLAYBACK,
        {"image_id": image_id},
        _work(source, copy, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return _out(state, image_id, source)


@router.post("/{image_id}/playback/cancel")
async def cancel_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Stop the conversion of a video."""
    source = await _video(state, session, image_id)
    if (job := _job_of(state, image_id)) is not None:
        state.playback_jobs.cancel(job.id)
    return _out(state, image_id, source)


@router.get("/{image_id}/playback/file")
async def playback_file(image_id: int, state: StateDep, session: SessionDep) -> FileResponse:
    """Return the playable copy of a video (ranges are served, so seeking works)."""
    source = await _video(state, session, image_id)
    copy = playback_path(state.settings.cache_dir, state.catalog.database, image_id)
    if not playback_ready(copy, source):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no playable copy")
    return FileResponse(copy, media_type="video/mp4")
