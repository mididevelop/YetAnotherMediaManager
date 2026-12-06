"""RAW+JPEG pairs: one catalog entry for a RAW file and the JPEG the camera wrote with it.

The RAW file leads (``path``), the JPEG is its *companion* (``companion_path``): it is
shown instead of the RAW preview and goes along with every file operation. Pairs are
formed by the folder import (:mod:`.folder_import`) and the Darktable import; this module
turns entries that are already in the catalog into pairs:

* the JPEG was imported first: its entry becomes the pair, ``path`` now points to the
  RAW file; rating, tags, texts, series and collections stay (they belong to the id);
* the RAW file was imported first: the JPEG becomes its companion.

Size, capture date and camera come from the RAW file, missing values from the JPEG;
tags of both sidecars are added. No file is touched, so this works with file protection
too. CNN embeddings belong to file paths: the next analysis encodes the pair's ``path``,
the JPEG's old embedding expires through the database maintenance.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    SOURCE_USER,
    TAKEN_EXIF,
    TAKEN_FILE,
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
)
from yamm.apps.thumbnail_viewer.tagging import TaggingError, ensure_tags, normalize_path
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: capture dates a pair may replace (read from a file, not set by Darktable or a prompt)
_FILE_DATES = frozenset({TAKEN_EXIF, TAKEN_FILE})


@dataclass(frozen=True, slots=True)
class PictureData:
    """What a file says about its picture (``None``: not known)."""

    width: int | None = None
    height: int | None = None
    taken_at: datetime | None = None
    taken_source: str | None = None
    camera: Mapping[str, object] = field(default_factory=dict)
    tags: Sequence[str] = ()


@dataclass(slots=True)
class CatalogPairs:
    """Catalog entries of the files of some pairs (by path)."""

    #: entries by their ``path`` (Darktable versions share one)
    by_path: dict[str, list[CatalogImage]] = field(default_factory=dict)
    #: entries by their ``companion_path``
    by_companion: dict[str, CatalogImage] = field(default_factory=dict)


async def catalog_pairs(session: AsyncSession, pairs: Mapping[Path, Path]) -> CatalogPairs:
    """Load the entries showing a RAW file or a JPEG of ``pairs`` (as file or companion)."""
    found = CatalogPairs()
    names = [str(p) for pair in pairs.items() for p in pair]
    for start in range(0, len(names), 5000):
        chunk = names[start : start + 5000]
        for image in await session.scalars(
            select(CatalogImage).where(
                CatalogImage.path.in_(chunk) | CatalogImage.companion_path.in_(chunk)
            )
        ):
            found.by_path.setdefault(image.path, []).append(image)
            if image.companion_path is not None:
                found.by_companion[image.companion_path] = image
    return found


def _takes_date(image: CatalogImage, data: PictureData, *, prefer: bool) -> bool:
    """Whether ``data``'s capture date replaces the entry's.

    A date from Darktable or a prompt always stays. Otherwise the leading file's EXIF date
    (``prefer``) replaces a date read from a file; a companion only fills a missing date
    or replaces a file's modification time by its EXIF date.
    """
    if data.taken_at is None:
        return False
    if image.taken_at is None:
        return True
    if image.taken_source not in _FILE_DATES or data.taken_source != TAKEN_EXIF:
        return False
    return prefer or image.taken_source == TAKEN_FILE


def _fill_from(image: CatalogImage, data: PictureData, *, prefer: bool) -> None:
    """Take size, date and camera from ``data``: all known values (``prefer``) or the gaps."""
    if data.width and (prefer or not image.width):
        image.width, image.height = data.width, data.height
    if _takes_date(image, data, prefer=prefer):
        image.taken_at, image.taken_source = data.taken_at, data.taken_source
    for key in CAMERA_FIELDS:
        value = data.camera.get(key)
        if value is not None and (prefer or getattr(image, key) is None):
            setattr(image, key, value)


async def _add_tags(session: AsyncSession, image_id: int, tags: Sequence[str]) -> None:
    valid = []
    for tag in tags:
        try:
            valid.append(normalize_path(tag))
        except TaggingError:
            continue
    if not valid:
        return
    await session.execute(
        insert(CatalogImageTag).on_conflict_do_nothing(),
        [
            {"image_id": image_id, "tag_id": tag.id, "source": SOURCE_USER}
            for tag in await ensure_tags(session, valid)
        ],
    )


async def make_raw_entry(
    session: AsyncSession, image: CatalogImage, raw: Path, data: PictureData
) -> None:
    """Turn the entry of a JPEG into the pair of ``raw`` and that JPEG (caller commits).

    The entry keeps its id and everything that belongs to it; ``path`` points to the RAW
    file, the JPEG becomes the companion. Size, date and camera come from ``data`` (the
    RAW file's), its sidecar tags are added.
    """
    jpeg = image.path
    image.companion_path = jpeg
    image.path = str(raw)
    image.filename = raw.name
    image.folder = str(PurePosixPath(str(raw)).parent)
    if image.source_path == jpeg:  # imported in YAMM; Darktable's path stays as it is
        image.source_path = str(raw)
    image.missing = False
    image.file_damage = image.file_error = None
    _fill_from(image, data, prefer=True)
    await session.execute(delete(CatalogRemovedFile).where(CatalogRemovedFile.path == str(raw)))
    await session.flush()
    await _add_tags(session, image.id, data.tags)
    log.info("paired %s with the RAW file %s", jpeg, raw)


async def attach_companion(
    session: AsyncSession, image: CatalogImage, jpeg: Path, data: PictureData
) -> None:
    """Make ``jpeg`` the companion of the RAW entry ``image`` (caller commits).

    ``data`` (the JPEG's) fills gaps in size, date and camera; its sidecar tags are added.
    """
    image.companion_path = str(jpeg)
    _fill_from(image, data, prefer=False)
    await session.execute(delete(CatalogRemovedFile).where(CatalogRemovedFile.path == str(jpeg)))
    await session.flush()
    await _add_tags(session, image.id, data.tags)
    log.info("paired %s with the JPEG %s", image.path, jpeg)
