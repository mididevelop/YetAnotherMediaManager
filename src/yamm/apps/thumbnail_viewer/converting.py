"""Convert catalog PSD images into JPEG files (``POST /api/files/convert``).

The flattened PSD (Photoshop's composite image, transparency on white) is written as
``<stem>.jpeg`` next to it (``<stem>_1.jpeg`` … if taken). The catalog image then points
to the JPEG and keeps everything else: tags, rating, texts, prompt, series and its
embeddings (the content is the same), like a moved file (:func:`.relocate.relocate_file`).
The PSD stays where it is and is remembered as removed, so the folder watch does not
bring it back; with ``trash`` it goes into the trash folder with its own XMP sidecars.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogRemovedFile
from yamm.apps.thumbnail_viewer.relocate import RelocateError, relocate_file
from yamm.apps.thumbnail_viewer.removal import sidecars_of
from yamm.apps.thumbnail_viewer.sizes import refresh_sizes
from yamm.shared.files import is_psd
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash

log = get_logger(__name__)

#: JPEG quality of converted PSD files
JPEG_QUALITY = 92


class ConvertError(OSError):
    """A PSD file that cannot be converted."""


@dataclass(slots=True)
class ConvertProgress:
    """Images converted so far, skipped (no PSD, missing) and failed (path → reason)."""

    total: int = 0
    done: int = 0
    converted: int = 0
    skipped: int = 0
    trashed: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    #: PSD path → JPEG path
    files: dict[str, str] = field(default_factory=dict)


def jpeg_target(source: Path) -> Path:
    """Return a free ``<stem>.jpeg`` (or ``<stem>_1.jpeg`` …) next to ``source``."""
    target = source.with_suffix(".jpeg")
    counter = 1
    while target.exists() or target.with_suffix(".jpg").exists():
        target = source.with_name(f"{source.stem}_{counter}.jpeg")
        counter += 1
    return target


def flatten(img: Image.Image) -> Image.Image:
    """Return ``img`` as RGB; transparent parts become white."""
    if img.mode in {"RGBA", "LA", "PA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def write_jpeg(source: Path, target: Path, quality: int = JPEG_QUALITY) -> tuple[int, int]:
    """Write the flattened ``source`` image as JPEG ``target``; return its size (blocking).

    Nothing is overwritten: an existing ``target`` raises ``FileExistsError``. A half
    written file is removed.
    """
    try:
        with Image.open(source) as img:
            img.load()
            icc = img.info.get("icc_profile")
            flat = flatten(img)
    except OSError as exc:
        raise ConvertError(f"cannot read {source.name}: {exc}") from exc
    try:
        with target.open("xb") as out:
            flat.save(out, "JPEG", quality=quality, icc_profile=icc, optimize=True)
    except FileExistsError:
        raise
    except OSError:
        target.unlink(missing_ok=True)
        raise
    return flat.size


def _trash_psd(source: Path, jpeg: Path, trash_dir: Path) -> dict[Path, Path]:
    """Move the PSD and its own sidecars (``bild.psd.xmp``) into the trash (blocking)."""
    group = [source, *sidecars_of(source, {jpeg})]
    return move_group_to_trash(group, trash_dir)


async def _switch(session: AsyncSession, source: Path, target: Path, size: tuple[int, int]) -> int:
    """Point the catalog images of ``source`` to ``target``; remember the PSD as removed."""
    report = await relocate_file(session, str(source), str(target))
    rows = await session.scalars(select(CatalogImage).where(CatalogImage.path == str(target)))
    for row in rows:
        row.filename = target.name
        row.width, row.height = size
        row.file_damage = row.file_error = None
        row.missing = False
    await refresh_sizes(session, [target])
    await session.execute(
        insert(CatalogRemovedFile).values(path=str(source)).on_conflict_do_nothing()
    )
    return report.images


async def convert_one(
    session_factory: async_sessionmaker[AsyncSession],
    source: Path,
    *,
    trash_dir: Path | None = None,
    quality: int = JPEG_QUALITY,
) -> Path:
    """Convert one catalog PSD into a JPEG next to it and point its images there.

    With ``trash_dir`` the PSD (and its own sidecars) goes into the trash afterwards.
    Raises :class:`ConvertError` (and the JPEG is removed again) if it fails.
    """
    target = await asyncio.to_thread(jpeg_target, source)
    size = await asyncio.to_thread(write_jpeg, source, target, quality)
    try:
        async with session_factory() as session:
            await _switch(session, source, target, size)
            await session.commit()
    except (RelocateError, OSError, ValueError) as exc:
        await asyncio.to_thread(target.unlink, missing_ok=True)
        raise ConvertError(f"{source.name}: {exc}") from exc
    log.info("converted %s into %s", source, target)
    if trash_dir is not None:
        try:
            await asyncio.to_thread(_trash_psd, source, target, trash_dir)
        except OSError as exc:  # the conversion stands; the PSD just stays
            log.warning("cannot move %s into the trash: %s", source, exc)
    return target


async def convert_images(
    session_factory: async_sessionmaker[AsyncSession],
    image_ids: Sequence[int],
    *,
    trash_dir: Path | None = None,
    quality: int = JPEG_QUALITY,
    progress: ConvertProgress | None = None,
) -> ConvertProgress:
    """Convert the PSD files of these catalog images (others are skipped)."""
    progress = progress or ConvertProgress()
    async with session_factory() as session:
        paths = sorted(
            set(
                await session.scalars(
                    select(CatalogImage.path).where(CatalogImage.id.in_(image_ids))
                )
            )
        )
    sources = [Path(p) for p in paths if is_psd(Path(p))]
    progress.skipped = len(paths) - len(sources)
    progress.total = len(sources)
    for source in sources:
        try:
            if not await asyncio.to_thread(source.is_file):
                raise ConvertError(f"file missing: {source}")
            target = await convert_one(
                session_factory, source, trash_dir=trash_dir, quality=quality
            )
        except OSError as exc:
            progress.failed[str(source)] = str(exc)
            log.warning("cannot convert %s: %s", source, exc)
        else:
            progress.converted += 1
            progress.files[str(source)] = str(target)
            if trash_dir is not None and not await asyncio.to_thread(source.exists):
                progress.trashed += 1
        progress.done += 1
    return progress
