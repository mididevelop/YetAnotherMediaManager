"""RAW+JPEG pairs: one catalog entry for a RAW file and the JPEG the camera wrote with it.

The RAW file leads (``path``), the JPEG is its *companion* (``companion_path``): it is
shown instead of the RAW preview and goes along with every file operation. Pairs are
formed by the folder import (:mod:`.folder_import`) and the Darktable import; this module
turns entries that are already in the catalog into pairs:

* the JPEG was imported first: its entry becomes the pair, ``path`` now points to the
  RAW file; rating, tags, texts, series and collections stay (they belong to the id);
* the RAW file was imported first: the JPEG becomes its companion.

By hand a pair can be split up again (:func:`detach_companions`: the JPEG gets an entry of
its own with a copy of rating, tags and fields) and two single entries of a RAW file and
its JPEG can be joined (:func:`join_pair`).

Size, capture date and camera come from the RAW file, missing values from the JPEG;
tags of both sidecars are added. No file is touched, so this works with file protection
too. CNN embeddings belong to file paths: the next analysis encodes the pair's ``path``,
the JPEG's old embedding expires through the database maintenance.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import delete, exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from yamm.apps.prompt_manager.models import PromptImage
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    EXIF_FIELDS,
    GPS_EXIF,
    GPS_FIELDS,
    GPS_USER,
    SOURCE_USER,
    TAKEN_EXIF,
    TAKEN_FILE,
    TEXT_FIELDS,
    CatalogCollectionImage,
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
    CatalogSeries,
)
from yamm.apps.thumbnail_viewer.sizes import refresh_sizes
from yamm.apps.thumbnail_viewer.tagging import TaggingError, ensure_tags, normalize_path
from yamm.shared.files import is_raw
from yamm.shared.logging import get_logger
from yamm.shared.raw import is_companion_candidate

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
    # the position as a whole, never over one removed by hand
    if data.camera.get("gps_latitude") is not None and image.gps_source != GPS_USER:
        if prefer or image.gps_latitude is None:
            for key in GPS_FIELDS:
                setattr(image, key, data.camera.get(key))
            image.gps_source = image.gps_source or GPS_EXIF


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
    await refresh_sizes(session, [raw])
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


class PairingError(ValueError):
    """Two entries cannot be joined to a pair (the message says why, in German)."""


#: values a detached JPEG copies from its pair (besides the tags)
_COPIED = (
    "rating",
    "rejected",
    "color_labels",
    "taken_at",
    "taken_source",
    *EXIF_FIELDS,
    "gps_source",
)


@dataclass(frozen=True, slots=True)
class Detached:
    """A pair split up by :func:`detach_companions`."""

    #: the RAW entry, now alone
    raw_id: int
    #: the JPEG's new entry
    jpeg_id: int


async def detach_companions(
    session: AsyncSession,
    image_ids: Sequence[int],
    size_of: Callable[[Path], tuple[int | None, int | None]],
) -> list[Detached]:
    """Split the pairs among ``image_ids``: each JPEG becomes an entry of its own (commits).

    The new entry copies rating, reject, colour labels, texts, capture date, camera and
    tags of the pair; series, prompt link and upscales stay with the RAW entry. ``size_of``
    reads the JPEG's dimensions (``None`` if it cannot be read). Entries without a
    companion are skipped. No file is touched.
    """
    pairs = list(
        await session.scalars(
            select(CatalogImage)
            .where(CatalogImage.id.in_(image_ids), CatalogImage.companion_path.is_not(None))
            .order_by(CatalogImage.id)
        )
    )
    done: list[Detached] = []
    jpegs: list[Path] = []
    now = datetime.now()
    for image in pairs:
        jpeg = Path(image.companion_path or "")
        jpegs.append(jpeg)
        width, height = size_of(jpeg)
        image.companion_path = None
        await session.flush()  # free the path before another entry shows it
        single = CatalogImage(
            path=str(jpeg),
            source_path=str(jpeg),
            folder=str(PurePosixPath(str(jpeg)).parent),
            filename=jpeg.name,
            version=0,
            width=width or image.width,
            height=height or image.height,
            media_type=image.media_type,
            imported_at=now,
            **{key: getattr(image, key) for key in (*_COPIED, *TEXT_FIELDS)},
        )
        single.color_labels = list(image.color_labels or [])
        session.add(single)
        await session.flush()
        tags = await session.execute(
            select(CatalogImageTag.tag_id, CatalogImageTag.source).where(
                CatalogImageTag.image_id == image.id
            )
        )
        rows = [{"image_id": single.id, "tag_id": t, "source": src} for t, src in tags.all()]
        if rows:
            await session.execute(insert(CatalogImageTag).on_conflict_do_nothing(), rows)
        done.append(Detached(raw_id=image.id, jpeg_id=single.id))
        log.info("detached the JPEG %s from %s", jpeg, image.path)
    await refresh_sizes(session, jpegs)
    await session.commit()
    return done


def _pair_order(first: CatalogImage, second: CatalogImage) -> tuple[CatalogImage, CatalogImage]:
    """Return (RAW entry, JPEG entry) of two entries that may form a pair, else raise."""
    raw, jpeg = (first, second) if is_raw(Path(first.path)) else (second, first)
    if not is_raw(Path(raw.path)) or not is_companion_candidate(Path(jpeg.path)):
        raise PairingError("Ein Paar braucht eine RAW-Datei und ein JPEG.")
    if raw.companion_path is not None or jpeg.companion_path is not None:
        raise PairingError("Einer der Einträge ist schon ein Paar.")
    raw_path, jpeg_path = PurePosixPath(raw.path), PurePosixPath(jpeg.path)
    if raw_path.parent != jpeg_path.parent or raw_path.stem.lower() != jpeg_path.stem.lower():
        raise PairingError(
            "RAW-Datei und JPEG müssen im selben Ordner liegen und gleich heißen "
            f"({raw_path.name}, {jpeg_path.name})."
        )
    return raw, jpeg


async def join_pair(session: AsyncSession, first_id: int, second_id: int) -> tuple[int, int]:
    """Join the single entries of a RAW file and its JPEG to a pair (commits).

    The RAW entry stays and gets the JPEG as companion (rules of the import: the RAW
    file's rating, labels and texts win, gaps are filled from the JPEG entry, tags are
    joined). Series, prompt link and places in albums move over if the RAW entry has none.
    The JPEG entry is dropped without being remembered as removed. Returns (RAW id,
    dropped JPEG id).
    """
    if first_id == second_id:
        raise PairingError("Für ein Paar braucht es zwei verschiedene Einträge.")
    found = {
        i.id: i
        for i in await session.scalars(
            select(CatalogImage).where(CatalogImage.id.in_([first_id, second_id]))
        )
    }
    if len(found) != 2:  # noqa: PLR2004 - the two entries of a pair
        raise LookupError("image not found")
    raw, jpeg = _pair_order(found[first_id], found[second_id])
    versions = await session.scalar(
        select(exists().where(CatalogImage.path == jpeg.path, CatalogImage.id != jpeg.id))
    )
    if versions:
        raise PairingError(f"{jpeg.filename} hat mehrere Versionen im Katalog.")
    _fill_gaps(raw, jpeg)
    if raw.series_id is None and jpeg.series_id is not None:
        raw.series_id, raw.series_pos = jpeg.series_id, jpeg.series_pos
        await session.execute(
            update(CatalogSeries).where(CatalogSeries.cover_id == jpeg.id).values(cover_id=raw.id)
        )
    has_prompt = await session.scalar(select(exists().where(PromptImage.image_id == raw.id)))
    if not has_prompt:
        await session.execute(
            update(PromptImage).where(PromptImage.image_id == jpeg.id).values(image_id=raw.id)
        )
    in_album = aliased(CatalogCollectionImage)
    await session.execute(  # its places in albums, unless the RAW entry has one there
        update(CatalogCollectionImage)
        .where(
            CatalogCollectionImage.image_id == jpeg.id,
            ~exists().where(
                in_album.collection_id == CatalogCollectionImage.collection_id,
                in_album.image_id == raw.id,
            ),
        )
        .values(image_id=raw.id)
        .execution_options(synchronize_session=False)
    )
    tags = await session.execute(
        select(CatalogImageTag.tag_id, CatalogImageTag.source).where(
            CatalogImageTag.image_id == jpeg.id
        )
    )
    rows = [{"image_id": raw.id, "tag_id": t, "source": src} for t, src in tags.all()]
    if rows:
        await session.execute(insert(CatalogImageTag).on_conflict_do_nothing(), rows)
    jpeg_id, jpeg_path = jpeg.id, jpeg.path
    await session.delete(jpeg)
    await session.flush()
    raw.companion_path = jpeg_path
    await session.execute(delete(CatalogRemovedFile).where(CatalogRemovedFile.path == jpeg_path))
    await session.commit()
    log.info("joined %s with the JPEG %s (entry %d dropped)", raw.path, jpeg_path, jpeg_id)
    return raw.id, jpeg_id


def _fill_gaps(raw: CatalogImage, jpeg: CatalogImage) -> None:
    """Fill what the RAW entry lacks from the JPEG entry (the RAW file's values win)."""
    if not raw.rating and jpeg.rating:
        raw.rating = jpeg.rating
    raw.rejected = raw.rejected or jpeg.rejected
    if not raw.color_labels and jpeg.color_labels:
        raw.color_labels = list(jpeg.color_labels)
    for key in TEXT_FIELDS:
        if not getattr(raw, key) and getattr(jpeg, key):
            setattr(raw, key, getattr(jpeg, key))
    data = PictureData(
        width=jpeg.width,
        height=jpeg.height,
        taken_at=jpeg.taken_at,
        taken_source=jpeg.taken_source,
        camera={key: getattr(jpeg, key) for key in EXIF_FIELDS},
    )
    _fill_from(raw, data, prefer=False)
