"""Thumbnails of catalog images: one folder per catalog, the files named by image id.

``<cache>/<database>/<id // 1000>/<id>_<size>.webp``, e.g. ``yamm_privat/12/12345_256.webp``.
A thumbnail is valid while its modification time equals the image file's
(:func:`yamm.shared.thumbnails.ensure_thumbnail`), so a changed file or an image switched
to its upscaled file is rendered again in place. Removing or deleting images drops their
thumbnails, deleting or resetting a catalog drops its folder, and the maintenance job
removes thumbnails of images that left the catalog any other way, and every other file
(e.g. the playable video copies older versions kept here).
"""

import re
import shutil
from collections.abc import Iterable
from pathlib import Path

from yamm.shared.logging import get_logger
from yamm.shared.thumbnails import FILES_DIR, Thumbnail, ensure_thumbnail

log = get_logger(__name__)

#: images per sub-folder (keeps folders small: 1000 ids × a few sizes)
BUCKET = 1000
_NAME = re.compile(r"(?P<id>\d+)_\d+\.webp")
#: database names of catalogs (``yamm``, ``yamm_privat``)
_DATABASE = re.compile(r"[a-z0-9_]+")


def catalog_dir(cache_dir: Path, database: str) -> Path:
    """Return the thumbnail folder of a catalog."""
    return cache_dir / database


def thumbnail_path(cache_dir: Path, database: str, image_id: int, size: int) -> Path:
    """Return where the thumbnail of a catalog image at ``size`` lives."""
    return catalog_dir(cache_dir, database) / str(image_id // BUCKET) / f"{image_id}_{size}.webp"


def image_thumbnail(
    image: Path,
    cache_dir: Path,
    database: str,
    image_id: int,
    size: int,
    companion: Path | None = None,
    poster: float | None = None,
) -> Thumbnail:
    """Return the thumbnail of catalog image ``image_id`` (file ``image``), rendered if needed.

    A RAW+JPEG pair shows its JPEG (``companion``), the camera's own rendering; if that
    is gone, the RAW file's preview. A video shows the frame at ``poster`` seconds if one
    was chosen by hand.
    """
    source = companion if companion is not None and companion.is_file() else None
    return ensure_thumbnail(
        image,
        thumbnail_path(cache_dir, database, image_id, size),
        (size, size),
        source=source,
        poster=poster,
    )


def drop_thumbnails(cache_dir: Path, database: str, image_ids: Iterable[int]) -> int:
    """Delete the thumbnails (all sizes) of these images; return how many (blocking)."""
    removed = 0
    for image_id in set(image_ids):
        folder = catalog_dir(cache_dir, database) / str(image_id // BUCKET)
        for thumb in folder.glob(f"{image_id}_*.webp"):
            thumb.unlink(missing_ok=True)
            removed += 1
    return removed


def prune_thumbnails(cache_dir: Path, database: str, image_ids: set[int]) -> int:
    """Delete the thumbnails of images not in ``image_ids``; return how many (blocking)."""
    root = catalog_dir(cache_dir, database)
    if not root.is_dir():
        return 0
    removed = 0
    for folder in [d for d in root.iterdir() if d.is_dir()]:
        for thumb in folder.iterdir():
            match = _NAME.fullmatch(thumb.name)
            if thumb.suffix == ".tmp" or (match and int(match["id"]) in image_ids):
                continue
            thumb.unlink(missing_ok=True)
            removed += 1
        if not any(folder.iterdir()):
            folder.rmdir()
    return removed


def drop_catalog(cache_dir: Path, database: str) -> None:
    """Delete the thumbnail folder of a catalog (deleted or reset)."""
    shutil.rmtree(catalog_dir(cache_dir, database), ignore_errors=True)


def _is_catalog_folder(folder: Path) -> bool:
    """Whether ``folder`` looks like a catalog's thumbnails (only numbered sub-folders)."""
    return bool(_DATABASE.fullmatch(folder.name)) and all(
        child.is_dir() and child.name.isdigit() for child in folder.iterdir()
    )


def prune_catalogs(cache_dir: Path, databases: Iterable[str]) -> list[str]:
    """Delete the folders of catalogs not among ``databases``; return their names.

    Only folders laid out like a catalog's thumbnails are touched.
    """
    if not cache_dir.is_dir():
        return []
    keep = {*databases, FILES_DIR}
    gone = [
        d.name
        for d in cache_dir.iterdir()
        if d.is_dir() and d.name not in keep and _is_catalog_folder(d)
    ]
    for name in gone:
        drop_catalog(cache_dir, name)
        log.info("removed the thumbnails of the deleted catalog %r", name)
    return gone
