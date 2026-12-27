"""Catalog images pointing to their upscaled file, and restoring their original.

Upscaling a catalog image writes ``<stem>_x<scale><suffix>`` next to the source; the
image (every Darktable version of the file) then points to that file: path, file name
and size change, tags, ratings, texts and the prompt stay. The original's path and size
are kept in ``original_*``; the original file stays where it is. Upscaling again starts
from the original and replaces the previous result (moved into the trash folder).
Restoring points the image back to the original and moves the upscaled file into the
trash folder.

Videos (upscaled by Video2X, :mod:`.video_upscale`) work the same; their length and
whether a browser plays them as they are (``video_playback``) are read again from the
file they point to.

Upscaling changes nothing of what an image shows: :func:`carry_embeddings` gives the
upscaled file the vectors of its original (similar-image and semantic search), so the
analysis only runs where the original had none yet.
"""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import MEDIA_VIDEO, CatalogImage
from yamm.apps.thumbnail_viewer.removal import sidecars_of
from yamm.apps.thumbnail_viewer.sizes import refresh_sizes
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.database import affected_rows
from yamm.shared.files import is_video
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash
from yamm.shared.video import VideoError, VideoMeta, probe

log = get_logger(__name__)


def _size(path: Path) -> tuple[int | None, int | None]:
    """Return the pixel size of ``path`` (``None`` if it cannot be read; blocking)."""
    if is_video(path):
        meta = _video_meta(path)
        return (meta.width, meta.height) if meta else (None, None)
    try:
        with Image.open(path) as img:
            return img.size
    except OSError:
        return None, None


def _video_meta(path: Path) -> VideoMeta | None:
    """Return size, length and playback plan of a video (``None`` if unreadable; blocking)."""
    try:
        return probe(path)
    except VideoError as exc:
        log.warning("cannot read video %s: %s", path, exc)
        return None


def _video_fields(row: CatalogImage, meta: VideoMeta | None) -> None:
    """Take length and playback plan of the video ``row`` now points to."""
    if row.media_type == MEDIA_VIDEO and meta is not None:
        row.duration = meta.duration
        row.video_playback = meta.playback.value if meta.playback else None


def _trash_upscaled(path: Path, original: Path, trash_dir: Path) -> dict[Path, Path]:
    """Move an upscaled file and its own XMP sidecars into the trash (blocking)."""
    group = ([path] if path.is_file() else []) + sidecars_of(path, {original})
    return move_group_to_trash(group, trash_dir) if group else {}


async def _forget(session: AsyncSession, paths: list[str]) -> None:
    """Drop the upscale records and embeddings of upscaled files that are gone."""
    if paths:
        await session.execute(delete(UpscaleResult).where(UpscaleResult.output_path.in_(paths)))
        await session.execute(delete(ImageEmbedding).where(ImageEmbedding.file_path.in_(paths)))


async def switch_to_upscaled(
    session: AsyncSession, source: Path, output: Path, trash_dir: Path
) -> int:
    """Point the catalog images of ``source`` to its upscaled ``output``.

    ``source`` is the original file (of images not switched yet, or switched before). A
    previous upscaled file is moved into ``trash_dir``. Commits; returns the number of
    switched rows.
    """
    rows = list(
        await session.scalars(
            select(CatalogImage).where(
                or_(
                    CatalogImage.original_path == str(source),
                    and_(CatalogImage.path == str(source), CatalogImage.original_path.is_(None)),
                )
            )
        )
    )
    if not rows:
        return 0
    width, height = await asyncio.to_thread(_size, output)
    meta = await asyncio.to_thread(_video_meta, output) if is_video(output) else None
    previous = sorted({r.path for r in rows if r.original_path and r.path != str(output)})
    for row in rows:
        if row.original_path is None:
            row.original_path = row.path
            row.original_width, row.original_height = row.width, row.height
        row.path, row.filename = str(output), output.name
        row.width, row.height, row.missing = width, height, False
        _video_fields(row, meta)
    await refresh_sizes(session, [output])
    await _forget(session, previous)
    await session.commit()
    for path in previous:
        try:
            await asyncio.to_thread(_trash_upscaled, Path(path), source, trash_dir)
        except OSError as exc:
            log.warning("cannot move the replaced upscale %s into the trash: %s", path, exc)
    log.info("%d catalog images of %s now show %s", len(rows), source, output)
    return len(rows)


async def carry_embeddings(session: AsyncSession, source: Path, output: Path) -> bool:
    """Give the catalog images now showing ``output`` the vectors of their original.

    The CNN vector of ``source`` (bound to the file path) is copied to ``output``; the
    SigLIP vectors (bound to the image) count as fresh again, since the upscaled file is
    newer than them. Commits; returns whether every image got both, i.e. no analysis is
    needed (``False`` also while an analysis extra is missing or never ran).
    """
    image_ids = list(
        await session.scalars(select(CatalogImage.id).where(CatalogImage.path == str(output)))
    )
    original = await session.scalar(
        select(ImageEmbedding).where(ImageEmbedding.file_path == str(source))
    )
    if original is not None:
        values = {
            "file_path": str(output),
            "embedding": original.embedding,
            "model_name": original.model_name,
            # the time of writing, not of the transaction's start (``now()``): that may
            # lie before the upscaled file was written, which would count as newer
            "updated_at": func.clock_timestamp(),
        }
        stmt = insert(ImageEmbedding).values(**values)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[ImageEmbedding.file_path],
                set_={k: stmt.excluded[k] for k in values if k != "file_path"},
            )
        )
    clip = affected_rows(
        await session.execute(
            update(ImageClipEmbedding)
            .where(ImageClipEmbedding.image_id.in_(image_ids))
            .values(updated_at=func.clock_timestamp())
        )
    )
    await session.commit()
    carried = original is not None and bool(image_ids) and clip == len(image_ids)
    log.debug("vectors of %s carried to %s: %s", source, output, carried)
    return carried


@dataclass(slots=True)
class RestoreReport:
    """Outcome of restoring originals."""

    #: catalog rows pointing to their original again
    restored: int = 0
    #: source → target of the upscaled files (and sidecars) moved into the trash
    moved: dict[str, str] = field(default_factory=dict)
    #: upscaled path → reason; these images keep their upscaled file
    failed: dict[str, str] = field(default_factory=dict)


async def restore_originals(
    session: AsyncSession, image_ids: list[int], trash_dir: Path
) -> RestoreReport:
    """Point the images back to their original; their upscaled files go into the trash.

    Images without an upscaled file are ignored. Commits.
    """
    report = RestoreReport()
    selected = await session.scalars(
        select(CatalogImage.path).where(
            CatalogImage.id.in_(image_ids), CatalogImage.original_path.is_not(None)
        )
    )
    paths = sorted(set(selected))
    rows = list(
        await session.scalars(
            select(CatalogImage).where(
                CatalogImage.path.in_(paths), CatalogImage.original_path.is_not(None)
            )
        )
    )
    originals = {r.path: Path(r.original_path) for r in rows if r.original_path}

    def move_all() -> None:
        for path, original in originals.items():
            if not original.is_file():
                report.failed[path] = f"original is gone: {original}"
                continue
            try:
                moved = _trash_upscaled(Path(path), original, trash_dir)
            except OSError as exc:
                report.failed[path] = str(exc)
                continue
            report.moved |= {str(s): str(t) for s, t in moved.items()}

    await asyncio.to_thread(move_all)
    done = [p for p in originals if p not in report.failed]
    metas = {
        p: await asyncio.to_thread(_video_meta, originals[p])
        for p in done
        if is_video(originals[p])
    }
    for row in rows:
        if row.path in done and row.original_path:
            original, meta = Path(row.original_path), metas.get(row.path)
            row.path, row.filename = str(original), original.name
            row.width, row.height = row.original_width, row.original_height
            row.original_path = row.original_width = row.original_height = None
            row.missing = False
            _video_fields(row, meta)
            report.restored += 1
    await refresh_sizes(session, [originals[p] for p in done])
    await _forget(session, done)
    await session.commit()
    log.info("restored %d originals (%d failed)", report.restored, len(report.failed))
    return report
