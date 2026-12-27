"""Replace videos with a browser-playable version (``/api/catalog/images/{id}/playback``).

Browsers play H.264/AAC in MP4 and VP8/VP9 in WebM, not avi, wmv, flv, mpg or most mkv. A
button in the lightbox starts a job that repacks the streams (when the codecs fit) or
encodes H.264 and AAC into ``<stem>.mp4`` next to the video (``<stem>_1.mp4`` … if taken;
an mp4 is replaced under its own name). The catalog image then points to the new file and
keeps everything else, like a converted PSD (:mod:`.converting`): tags, rating, texts,
prompt, series, embeddings. The old file goes into the trash folder with its own XMP
sidecars and is remembered as removed, so the folder watch does not bring it back. The
new file keeps the old one's modification time. Refused with file protection.

Whether a video needs this is decided by the import already (``video_playback``: the
tile marks it, the lightbox offers the button right away); videos imported before that
get it from a job at the start of their catalog (:func:`plan_videos`) or the catalog
check (:mod:`.maintenance`).
"""

import asyncio
import os
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.catalog import get_image
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.models import (
    DAMAGE_UNREADABLE,
    MEDIA_VIDEO,
    CatalogImage,
    CatalogRemovedFile,
)
from yamm.apps.thumbnail_viewer.relocate import RelocateError, relocate_file
from yamm.apps.thumbnail_viewer.removal import sidecars_of
from yamm.apps.thumbnail_viewer.sizes import refresh_sizes
from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_thumbnails
from yamm.shared.database import affected_rows
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobStatus
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash
from yamm.shared.video import (
    VIDEO_MISSING,
    PlaybackPlan,
    VideoError,
    convert_for_playback,
    playback_plan,
    probe,
    video_installed,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/catalog/images", tags=["playback"])

#: job kind of converting one video
PLAYBACK = "playback"

#: videos looked at between two commits
CHUNK = 256

type PlaybackState = Literal["none", "queued", "running", "ready", "failed"]


@dataclass(slots=True)
class PlaybackProgress:
    """Live state of one conversion."""

    plan: str | None = None
    fraction: float = 0.0


@dataclass(slots=True)
class VideoCheckProgress:
    """Live state of :func:`plan_videos`."""

    total: int = 0
    checked: int = 0
    #: videos no browser plays as they are
    videos_to_convert: int = 0
    failed: int = 0


class PlaybackOut(BaseModel):
    """Whether a video was replaced by a browser-playable version, or how far it is."""

    state: PlaybackState
    #: ``native``: the file is fine for browsers (then the browser lacks the codec itself)
    plan: str | None = None
    progress: float = 0.0
    error: str | None = None
    job_id: str | None = None
    #: ``ready``: the new file (a fresh address, so the browser does not reuse the old one)
    url: str | None = None


def mp4_target(source: Path) -> Path:
    """Return where the playable version of ``source`` goes.

    That is ``source`` itself for an mp4, else a free ``<stem>.mp4`` (``<stem>_1.mp4`` …)
    next to it.
    """
    if source.suffix.lower() == ".mp4":
        return source
    target, counter = source.with_suffix(".mp4"), 1
    while target.exists():
        target = source.with_name(f"{source.stem}_{counter}.mp4")
        counter += 1
    return target


def _swap_in_place(source: Path, part: Path, trash_dir: Path) -> None:
    """Move the old mp4 into the trash and ``part`` to its name (blocking).

    Its sidecars stay: they belong to the name, which does not change.
    """
    moved = move_group_to_trash([source], trash_dir)
    try:
        part.replace(source)
    except OSError:
        os.replace(moved[source], source)  # put the old file back
        raise


async def _point_to(
    session: AsyncSession,
    source: Path,
    target: Path,
    size: tuple[int | None, int | None, float | None],
) -> None:
    """Point the catalog images of ``source`` to ``target`` (the caller commits)."""
    if target != source:
        await relocate_file(session, str(source), str(target))
        await session.execute(
            insert(CatalogRemovedFile).values(path=str(source)).on_conflict_do_nothing()
        )
    width, height, duration = size
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.path == str(target))
        .values(
            filename=target.name,
            width=width,
            height=height,
            duration=duration,
            video_playback=PlaybackPlan.NATIVE.value,
            missing=False,
            file_damage=None,
            file_error=None,
        )
        .execution_options(synchronize_session=False)
    )
    await refresh_sizes(session, [target])


async def remember_plan(session: AsyncSession, plans: dict[str, PlaybackPlan]) -> int:
    """Store what a browser needs for the videos at these paths (the caller commits).

    Returns the number of catalog rows that changed.
    """
    changed = 0
    for path, plan in plans.items():
        result = await session.execute(
            update(CatalogImage)
            .where(
                CatalogImage.path == path,
                CatalogImage.media_type == MEDIA_VIDEO,
                CatalogImage.video_playback.is_distinct_from(plan.value),
            )
            .values(video_playback=plan.value)
            .execution_options(synchronize_session=False)
        )
        changed += affected_rows(result)
    return changed


def _undecided() -> ColumnElement[bool]:
    """Match readable videos of which nobody looked yet whether a browser plays them."""
    return and_(
        CatalogImage.media_type == MEDIA_VIDEO,
        CatalogImage.video_playback.is_(None),
        CatalogImage.missing.is_(False),
        CatalogImage.file_damage.is_distinct_from(DAMAGE_UNREADABLE),
    )


async def any_undecided(session: AsyncSession) -> bool:
    """Whether :func:`plan_videos` has something to do."""
    return video_installed() and bool(
        await session.scalar(select(select(1).where(_undecided()).exists()))
    )


async def plan_videos(
    session_factory: async_sessionmaker[AsyncSession],
    progress: VideoCheckProgress | None = None,
    cancel: CancelToken | None = None,
    workers: int | None = None,
) -> VideoCheckProgress:
    """Decide for the videos imported before the import did whether a browser plays them.

    Only the headers of the files are read. A video that cannot be read stays undecided.
    """
    progress = progress or VideoCheckProgress()

    def plan_of(path: str) -> PlaybackPlan | None:
        try:
            return playback_plan(Path(path))
        except OSError as exc:
            log.warning("cannot tell whether a browser plays %s: %s", path, exc)
            return None

    async with session_factory() as session:
        paths = (
            await session.scalars(
                select(CatalogImage.path).where(_undecided()).distinct().order_by(CatalogImage.path)
            )
        ).all()
    progress.total = len(paths)
    with ThreadPoolExecutor(workers, "yamm-video-check") as pool:
        for chunk in batched(paths, CHUNK, strict=False):
            if cancel is not None:
                cancel.check()
            found = await asyncio.to_thread(lambda chunk=chunk: list(pool.map(plan_of, chunk)))
            plans = {p: plan for p, plan in zip(chunk, found, strict=True) if plan is not None}
            async with session_factory() as session:
                await remember_plan(session, plans)
                await session.commit()
            progress.checked += len(chunk)
            progress.failed += len(chunk) - len(plans)
            progress.videos_to_convert += sum(p is not PlaybackPlan.NATIVE for p in plans.values())
    return progress


async def replace_with_playable(
    session_factory: async_sessionmaker[AsyncSession],
    source: Path,
    plan: PlaybackPlan,
    trash_dir: Path,
    progress: PlaybackProgress | None = None,
    token: CancelToken | None = None,
) -> Path:
    """Convert ``source`` into a browser-playable mp4 and let the catalog point to it.

    Returns the new file. The old one goes into the trash with its own sidecars; if that
    fails, it stays (and is remembered as removed). On an error before the catalog
    switched, nothing changes and the half written file is removed.
    """
    progress = progress or PlaybackProgress()
    target = await asyncio.to_thread(mp4_target, source)
    part = target.with_name(f"{target.name}.tmp")

    def convert() -> tuple[int | None, int | None, float | None]:
        convert_for_playback(
            source,
            part,
            plan,
            lambda value: setattr(progress, "fraction", value),
            token.check if token else lambda: None,
        )
        stat = source.stat()
        os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        meta = probe(part)
        return meta.width, meta.height, meta.duration

    try:
        size = await asyncio.to_thread(convert)
        if target == source:
            await asyncio.to_thread(_swap_in_place, source, part, trash_dir)
            async with session_factory() as session:
                await _point_to(session, source, target, size)
                await session.commit()
            log.info("replaced %s by a browser-playable version", source)
            return target
        if await asyncio.to_thread(target.exists):
            raise FileExistsError(f"{target} exists")
        await asyncio.to_thread(part.rename, target)
    finally:
        await asyncio.to_thread(part.unlink, missing_ok=True)
    try:
        async with session_factory() as session:
            await _point_to(session, source, target, size)
            await session.commit()
    except (RelocateError, OSError) as exc:
        await asyncio.to_thread(target.unlink, missing_ok=True)
        raise VideoError(f"{source.name}: {exc}") from exc
    log.info("replaced %s by %s", source, target)
    try:
        group = [source, *await asyncio.to_thread(sidecars_of, source, {target})]
        await asyncio.to_thread(move_group_to_trash, group, trash_dir)
    except OSError as exc:  # the replacement stands; the old file just stays
        log.warning("cannot move %s into the trash: %s", source, exc)
    return target


def _job_of(state: AppState, image_id: int) -> Job | None:
    return next(
        (j for j in state.playback_jobs.list() if j.params.get("image_id") == image_id), None
    )


def _out(state: AppState, image_id: int) -> PlaybackOut:
    job = _job_of(state, image_id)
    if job is None:
        return PlaybackOut(state="none")
    progress = job.progress if isinstance(job.progress, PlaybackProgress) else None
    plan = progress.plan if progress else None
    if job.status in ACTIVE:
        return PlaybackOut(
            state="running" if job.status is JobStatus.RUNNING else "queued",
            plan=plan,
            progress=progress.fraction if progress else 0.0,
            job_id=job.id,
        )
    if job.status is JobStatus.FAILED:
        return PlaybackOut(state="failed", plan=plan, error=job.error, job_id=job.id)
    result = job.result if isinstance(job.result, dict) else {}
    if job.status is JobStatus.DONE and (name := result.get("filename")):
        url = f"/api/catalog/images/{image_id}/file?f={quote(name)}&v={job.id[:8]}"
        return PlaybackOut(state="ready", plan=plan, progress=1.0, job_id=job.id, url=url)
    return PlaybackOut(state="none", plan=plan, job_id=job.id)


async def _video(session: SessionDep, image_id: int) -> Path:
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


def _work(
    state: AppState, image_id: int, source: Path, progress: PlaybackProgress, token: CancelToken
) -> Callable[[], Awaitable[dict[str, str]]]:
    # bound now: the catalog in use may change while the job waits
    session_factory, trash_dir = state.session_factory, state.settings.trash_dir
    cache_dir, database = state.settings.cache_dir, state.catalog.database

    async def work() -> dict[str, str]:
        plan = await asyncio.to_thread(playback_plan, source)
        progress.plan = plan.value
        if plan is PlaybackPlan.NATIVE:
            async with session_factory() as session:
                await remember_plan(session, {str(source): plan})
                await session.commit()
            return {"plan": plan.value}
        target = await replace_with_playable(
            session_factory, source, plan, trash_dir, progress, token
        )
        await asyncio.to_thread(drop_thumbnails, cache_dir, database, [image_id])
        return {"plan": plan.value, "path": str(target), "filename": target.name}

    return work


@router.get("/{image_id}/playback")
async def get_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Return the state of replacing a video by a browser-playable version."""
    await _video(session, image_id)
    return _out(state, image_id)


@router.post("/{image_id}/playback", status_code=status.HTTP_202_ACCEPTED)
async def start_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Replace a video by a browser-playable version in the background."""
    source = await _video(session, image_id)
    if state.catalog.protect_files:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"catalog {state.catalog.name!r} protects its files: "
            "the video cannot be replaced by a browser-playable version",
        )
    if not video_installed():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, VIDEO_MISSING)
    current = _out(state, image_id)
    if current.state in {"queued", "running", "ready"}:
        return current
    progress, token = PlaybackProgress(), CancelToken()
    state.playback_jobs.submit(
        PLAYBACK,
        {"image_id": image_id},
        _work(state, image_id, source, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return _out(state, image_id)


@router.post("/{image_id}/playback/cancel")
async def cancel_playback(image_id: int, state: StateDep, session: SessionDep) -> PlaybackOut:
    """Stop the conversion of a video."""
    await _video(session, image_id)
    if (job := _job_of(state, image_id)) is not None:
        state.playback_jobs.cancel(job.id)
    return _out(state, image_id)
