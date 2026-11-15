"""Add the images of a folder to the catalog (images that never were in Darktable).

Size, capture date (EXIF ``DateTimeOriginal``, else the file's modification time until a
prompt's creation date replaces it), camera, lens and exposure come from the file;
rating, color labels, reject flag, tags and the descriptive fields (title, description,
creator, publisher, rights, notes) from an XMP sidecar if one exists, so data exported
by YAMM or another DAM tool comes back; prompt sidecars (``*.json``) next to the images
are read and linked afterwards. Files already in the catalog are skipped, which makes a repeated
import cheap and safe; so are the PNG/WebP variants of an image in a Tornado export set
(:mod:`yamm.shared.export_sets`). The folder watch (:mod:`.watch`) imports only the new
files it found (``files``).
"""

import asyncio
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.prompt_manager.importer import import_prompts
from yamm.apps.thumbnail_viewer.maintenance import default_workers
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    MEDIA_IMAGE,
    MEDIA_PDF,
    MEDIA_VIDEO,
    SOURCE_USER,
    TAKEN_EXIF,
    TAKEN_FILE,
    TAKEN_PDF,
    TAKEN_VIDEO,
    TEXT_FIELDS,
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
)
from yamm.apps.thumbnail_viewer.removal import remove_variants
from yamm.apps.thumbnail_viewer.tagging import TaggingError, ensure_tags, normalize_path
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar
from yamm.shared import pdf
from yamm.shared.export_sets import drop_variants
from yamm.shared.files import is_pdf, is_video, iter_media
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.video import VIDEO_MISSING, probe, video_installed

log = get_logger(__name__)

CHUNK = 200
_EXIF_IFD = 0x8769
_DATE_TIME_ORIGINAL = 36867
_DATE_TIME = 306
_MAKE, _MODEL = 0x010F, 0x0110
_EXPOSURE_TIME, _F_NUMBER, _ISO, _FOCAL_LENGTH, _LENS_MODEL = (
    0x829A,
    0x829D,
    0x8827,
    0x920A,
    0xA434,
)


@dataclass(slots=True)
class FolderImportProgress:
    """Live counters of a folder import."""

    total: int = 0
    checked: int = 0
    imported: int = 0
    already_known: int = 0
    #: PNG/WebP copies of an image in an export set (not catalogued)
    variants: int = 0
    #: such copies imported earlier, now removed from the catalog
    variants_removed: int = 0
    with_sidecar: int = 0
    failed: int = 0
    #: prompt sidecars read and images of the folder(s) linked to a prompt
    prompts: int = 0
    with_prompt: int = 0
    seconds: float = 0.0
    current: str | None = None


@dataclass(frozen=True, slots=True)
class _FileMeta:
    path: Path
    width: int | None = None
    height: int | None = None
    taken_at: datetime | None = None
    taken_source: str | None = None
    media_type: str = MEDIA_IMAGE
    duration: float | None = None
    sidecar: XmpMetadata | None = None
    error: str | None = None
    camera: dict[str, object] = field(default_factory=dict)


def _exif_text(value: object) -> str | None:
    text = value.strip().strip("\x00").strip() if isinstance(value, str) else ""
    return text or None


def _exif_number(value: object) -> float | None:
    if isinstance(value, tuple):  # some files store a list of values
        value = value[0] if value else None
    try:
        number = float(value)  # type: ignore[arg-type]  # IFDRational, int, float
    except TypeError, ValueError, ZeroDivisionError:
        return None
    return number if number > 0 else None


def exif_camera(img: Image.Image) -> dict[str, object]:
    """Camera, lens and exposure from the EXIF data (``CAMERA_FIELDS`` keys)."""
    exif = img.getexif()
    ifd = exif.get_ifd(_EXIF_IFD)
    iso = _exif_number(ifd.get(_ISO))
    exposure = _exif_number(ifd.get(_EXPOSURE_TIME))
    aperture = _exif_number(ifd.get(_F_NUMBER))
    focal = _exif_number(ifd.get(_FOCAL_LENGTH))
    return {
        "camera_maker": _exif_text(exif.get(_MAKE)),
        "camera_model": _exif_text(exif.get(_MODEL)),
        "lens": _exif_text(ifd.get(_LENS_MODEL)),
        "exposure_time": round(exposure, 6) if exposure else None,
        "aperture": round(aperture, 2) if aperture else None,
        "iso": round(iso) if iso else None,
        "focal_length": round(focal, 1) if focal else None,
    }


def _exif_date(img: Image.Image) -> datetime | None:
    exif = img.getexif()
    raw = exif.get_ifd(_EXIF_IFD).get(_DATE_TIME_ORIGINAL) or exif.get(_DATE_TIME)
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip().rstrip("\x00")[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _read_video_meta(path: Path) -> _FileMeta:
    """Read size, length, creation date and sidecar metadata of one video (blocking)."""
    try:
        meta = probe(path)
        taken, source = meta.created_at, TAKEN_VIDEO
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except OSError as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(
        path,
        meta.width,
        meta.height,
        taken,
        source,
        MEDIA_VIDEO,
        meta.duration,
        read_sidecar(path),
    )


def _read_pdf_meta(path: Path) -> _FileMeta:
    """Read the first page's size, creation date and sidecar metadata of a PDF (blocking)."""
    try:
        meta = pdf.probe(path)
        taken, source = meta.created_at, TAKEN_PDF
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except OSError as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(
        path, meta.width, meta.height, taken, source, MEDIA_PDF, sidecar=read_sidecar(path)
    )


def read_file_meta(path: Path) -> _FileMeta:
    """Read size, capture date and sidecar metadata of one image, video or PDF (blocking).

    Without an EXIF date the file's modification time is used.
    """
    if is_video(path):
        return _read_video_meta(path)
    if is_pdf(path):
        return _read_pdf_meta(path)
    try:
        with Image.open(path) as img:
            width, height = img.size
            taken = _exif_date(img)
            camera = exif_camera(img)
        source = TAKEN_EXIF
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except (UnidentifiedImageError, OSError) as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(path, width, height, taken, source, sidecar=read_sidecar(path), camera=camera)


def file_date(path: Path) -> datetime:
    """Return the modification time of ``path`` as local time (blocking)."""
    return datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)


def _valid_tags(tags: Sequence[str]) -> list[str]:
    """Normalised sidecar tags; Darktable's internal ``darktable|…`` tags are dropped."""
    valid = []
    for tag in tags:
        try:
            valid.append(normalize_path(tag))
        except TaggingError:
            continue
    return valid


async def _store(session: AsyncSession, metas: Sequence[_FileMeta]) -> None:
    """Insert one chunk of images and their sidecar tags."""
    now = datetime.now()
    rows = []
    for meta in metas:
        side = meta.sidecar or XmpMetadata()
        rows.append(
            {
                "darktable_id": None,
                "path": str(meta.path),
                "source_path": str(meta.path),
                "folder": str(meta.path.parent),
                "filename": meta.path.name,
                "version": 0,
                "width": meta.width,
                "height": meta.height,
                "taken_at": meta.taken_at,
                "taken_source": meta.taken_source,
                "media_type": meta.media_type,
                "duration": meta.duration,
                "imported_at": now,
                "rating": side.rating,
                "rejected": side.rejected,
                "color_labels": list(side.color_labels),
                **dict.fromkeys(CAMERA_FIELDS),  # videos carry no EXIF: same keys in every row
                **meta.camera,
                **{f: getattr(side, f) for f in TEXT_FIELDS},
            }
        )
    inserted = await session.execute(
        insert(CatalogImage).values(rows).returning(CatalogImage.path, CatalogImage.id)
    )
    ids = dict(inserted.all())
    await session.execute(delete(CatalogRemovedFile).where(CatalogRemovedFile.path.in_(list(ids))))
    links = []
    for meta in metas:
        if meta.sidecar and (tags := _valid_tags(meta.sidecar.tags)):
            for tag in await ensure_tags(session, tags):
                links.append({"image_id": ids[str(meta.path)], "tag_id": tag.id})
    if links:
        await session.execute(
            insert(CatalogImageTag).on_conflict_do_nothing(),
            [link | {"source": SOURCE_USER} for link in links],
        )


async def import_folder(
    session_factory: async_sessionmaker[AsyncSession],
    folder: Path,
    *,
    recursive: bool = True,
    files: Sequence[Path] | None = None,
    workers: int | None = None,
    progress: FolderImportProgress | None = None,
    cancel: CancelToken | None = None,
) -> FolderImportProgress:
    """Add all images below ``folder`` that are not in the catalog yet.

    With ``files`` only these images are imported (without looking for variants) and
    only their folders' prompt sidecars are read. Every chunk is committed on its own, so
    an interrupted import keeps what it added. ``cancel`` stops it while it walks the
    folders, between chunks and between the prompt folders (raising
    :class:`~yamm.shared.jobs.JobCancelledError`); the chunks done stay.
    """
    progress = progress or FolderImportProgress()
    start = time.perf_counter()
    if files is None:
        files, variants = await asyncio.to_thread(
            lambda: drop_variants(
                iter_media(folder, recursive=recursive, check=cancel.check if cancel else None)
            )
        )
        prompt_roots, prompt_recursive = [folder], recursive
    else:
        given = files
        files, variants = await asyncio.to_thread(lambda: [p for p in given if p.is_file()]), []
        prompt_roots, prompt_recursive = sorted({p.parent for p in files}), False
    if not video_installed() and any(is_video(p) for p in files):
        log.warning("videos are not imported: %s", VIDEO_MISSING)
        files = [p for p in files if not is_video(p)]
    progress.total = len(files)
    progress.variants = len(variants)
    with ThreadPoolExecutor(workers or default_workers(), "yamm-folder-import") as pool:
        for chunk in batched(files, CHUNK, strict=False):
            if cancel is not None:
                cancel.check()
            progress.current = str(chunk[0])
            async with session_factory() as session:
                names = [str(p) for p in chunk]
                # originals of images switched to their upscaled file count as known
                known = set(
                    await session.scalars(
                        select(CatalogImage.path).where(CatalogImage.path.in_(names))
                    )
                ) | set(
                    await session.scalars(
                        select(CatalogImage.original_path).where(
                            CatalogImage.original_path.in_(names)
                        )
                    )
                )
                new = [p for p in chunk if str(p) not in known]
                metas = await asyncio.to_thread(lambda new=new: list(pool.map(read_file_meta, new)))
                good = [m for m in metas if m.error is None]
                for meta in metas:
                    if meta.error:
                        log.warning("cannot import %s: %s", meta.path, meta.error)
                if good:
                    await _store(session, good)
                await session.commit()
            progress.checked += len(chunk)
            progress.already_known += len(chunk) - len(new)
            progress.imported += len(good)
            progress.with_sidecar += sum(m.sidecar is not None for m in good)
            progress.failed += len(metas) - len(good)
            progress.seconds = round(time.perf_counter() - start, 1)
    async with session_factory() as session:
        progress.variants_removed = await remove_variants(session)
    progress.current = "Prompts"
    prompts = await import_prompts(
        session_factory, prompt_roots, recursive=prompt_recursive, cancel=cancel
    )
    progress.prompts = prompts.files - prompts.ignored
    progress.with_prompt = prompts.linked
    progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    log.info("folder import of %s done: %s", folder, progress)
    return progress
