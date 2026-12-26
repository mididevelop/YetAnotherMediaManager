"""Thumbnail generation and caching.

A thumbnail lives at a fixed place per image (the caller decides where) and is valid
while its modification time equals the image file's: rendering copies the image's
``mtime`` onto the thumbnail, so a changed or replaced file (even an older copy) is
rendered again in place and no stale files pile up.

Thumbnails of arbitrary files (the folder view) mirror the file's path below
``<cache>/_folders/`` (``/pics/a.jpg`` at 256 px: ``_folders/pics/a.jpg_256.webp``), so
those of vanished files can be found and pruned.

A truncated file (e.g. a JPEG whose end is missing) fails Pillow's normal decoding; it
is decoded again in Pillow's tolerant mode, which fills the missing part with grey, and
the result says so (``truncated``). Files Pillow cannot read at all raise.

Images are turned upright by their EXIF orientation (a portrait photo stored lying on
its side stands). Thumbnails cached before that are still valid by their modification
time; the catalog check drops those of turned images once per catalog, and of the folder
view once in all (:func:`upright_marker`), so they are rendered again.

Videos show a poster frame, PDFs their first page, camera RAW files their embedded
preview (:mod:`.raw`). A *display copy* is a thumbnail at ``DISPLAY_SIZE`` of an image
browsers cannot show (PSD, TIFF, RAW): the lightbox shows it instead of the file.
"""

import os
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFile

from yamm.shared.exif import is_turned, upright_method
from yamm.shared.media import open_picture
from yamm.shared.raw import MIN_DISPLAY_PREVIEW

DEFAULT_SIZE = (256, 256)
#: longest side of a display copy (PSD, TIFF, RAW in the lightbox)
DISPLAY_SIZE = 4096
#: folder of the thumbnails of arbitrary files (folder view) inside the cache
FILES_DIR = "_folders"
_SIZED = re.compile(r"(?P<name>.+)_\d+\.webp")

#: Pillow's message for a file that ends too early (``OSError``)
TRUNCATED_MESSAGE = "image file is truncated"


@dataclass(frozen=True, slots=True)
class Thumbnail:
    """A cached thumbnail; ``created`` when the image was decoded for it just now."""

    path: Path
    created: bool
    #: the image ends too early (thumbnail decoded in tolerant mode); only known when created
    truncated: bool = False


class _DecodeMode:
    """Guard for Pillow's global ``LOAD_TRUNCATED_IMAGES`` flag.

    Strict decodes (the normal case) run in parallel; a tolerant decode waits until
    none is running and blocks new ones meanwhile, so no strict decode ever runs with
    the flag set (it would hide its own truncation).
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._strict = 0
        self._tolerant = False

    @contextmanager
    def strict(self) -> Generator[None]:
        with self._cond:
            self._cond.wait_for(lambda: not self._tolerant)
            self._strict += 1
        try:
            yield
        finally:
            with self._cond:
                self._strict -= 1
                self._cond.notify_all()

    @contextmanager
    def tolerant(self) -> Generator[None]:
        with self._cond:
            self._cond.wait_for(lambda: not self._tolerant and not self._strict)
            self._tolerant = True
            ImageFile.LOAD_TRUNCATED_IMAGES = True
        try:
            yield
        finally:
            with self._cond:
                ImageFile.LOAD_TRUNCATED_IMAGES = False
                self._tolerant = False
                self._cond.notify_all()


_mode = _DecodeMode()


def is_truncated_error(exc: BaseException) -> bool:
    """Whether ``exc`` is Pillow's error for a file that ends too early."""
    return isinstance(exc, OSError) and TRUNCATED_MESSAGE in str(exc)


def _write(image: Path, tmp: Path, size: tuple[int, int], poster: float | None) -> None:
    # a RAW file's embedded preview serves if it is about as big as the result
    with open_picture(image, min(max(size), MIN_DISPLAY_PREVIEW), poster) as img:
        upright = upright_method(img)
        img.thumbnail(size)  # first: JPEGs are decoded at a reduced scale
        (img.transpose(upright) if upright is not None else img).save(tmp, "WEBP")


def _render(image: Path, tmp: Path, size: tuple[int, int], poster: float | None) -> bool:
    """Write the thumbnail to ``tmp``; return whether the file had to be read tolerantly."""
    try:
        with _mode.strict():
            _write(image, tmp, size, poster)
        return False
    except OSError as exc:
        if not is_truncated_error(exc):
            raise
    with _mode.tolerant():
        _write(image, tmp, size, poster)
    return True


def ensure_thumbnail(
    image: Path,
    target: Path,
    size: tuple[int, int] = DEFAULT_SIZE,
    *,
    source: Path | None = None,
    poster: float | None = None,
) -> Thumbnail:
    """Return the thumbnail of ``image`` at ``target``, rendering it unless it is current.

    ``source`` is the file to decode instead (the JPEG of a RAW+JPEG pair); the thumbnail
    is then current while it carries the later modification time of both files.
    ``poster`` is the second of a video's poster frame chosen by hand (whoever changes it
    drops the cached thumbnails).

    Raises Pillow's errors (``UnidentifiedImageError``, ``OSError``, ...) for files that
    cannot be read even in tolerant mode, and ``OSError`` if ``image`` is gone.
    """
    stamp = image.stat().st_mtime_ns
    if source is not None:
        stamp = max(stamp, source.stat().st_mtime_ns)
    try:
        if target.stat().st_mtime_ns == stamp:
            return Thumbnail(target, created=False)
    except FileNotFoundError:
        pass
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        try:
            truncated = _render(source or image, tmp, size, poster)
        except Exception:
            target.unlink(missing_ok=True)  # it showed an older, readable version
            raise
        os.utime(tmp, ns=(stamp, stamp))  # marks the version of the image it shows
        tmp.replace(target)  # atomic: parallel workers and requests never see half a file
    finally:
        tmp.unlink(missing_ok=True)
    return Thumbnail(target, created=True, truncated=truncated)


def file_thumbnail_path(cache_dir: Path, image: Path, size: int) -> Path:
    """Return where the thumbnail of an arbitrary file lives (path mirrored)."""
    resolved = image.resolve()
    return cache_dir / FILES_DIR / Path(*resolved.parts[1:]).parent / f"{resolved.name}_{size}.webp"


def get_thumbnail(image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE) -> Path:
    """Return the cached thumbnail of an arbitrary file (folder view), creating it if needed."""
    return ensure_thumbnail(image, file_thumbnail_path(cache_dir, image, size[0]), size).path


def upright_marker(cache_dir: Path, name: str) -> Path:
    """Marker: the old thumbnails of ``name`` (a catalog, or ``FILES_DIR``) were turned.

    It lies in the cache root, not in the catalog's folder (that holds only numbered
    folders).
    """
    return cache_dir / f".upright-{name}"


def lens_marker(cache_dir: Path, name: str) -> Path:
    """Marker: the catalog check named the missing lenses of ``name`` from their files.

    Lenses without ``LensModel`` are named after EXIF ``LensSpecification`` now; one run
    of the catalog check fills them in for images imported before (like
    :func:`upright_marker`).
    """
    return cache_dir / f".lens-names-{name}"


def gps_marker(cache_dir: Path, name: str) -> Path:
    """Marker: the catalog check read the positions of ``name``'s images from their files.

    Positions are read from the EXIF data now (``specs/gps.md``); one run of the catalog
    check reads them for images imported before (like :func:`upright_marker`).
    """
    return cache_dir / f".gps-{name}"


def poster_marker(cache_dir: Path, name: str) -> Path:
    """Marker: the catalog check dropped the thumbnails of ``name``'s dim video posters.

    Poster frames skip dim openings now (:func:`yamm.shared.video.poster_frame`); one run
    of the catalog check renders the videos whose cached thumbnail is dim again (like
    :func:`upright_marker`).
    """
    return cache_dir / f".posters-{name}"


def prune_file_thumbnails(cache_dir: Path) -> int:
    """Delete the folder-view thumbnails of files that are gone; return how many (blocking).

    The first run also deletes those of images that have to be turned upright (cached
    before thumbnails were turned), so they are rendered again.
    """
    root = cache_dir / FILES_DIR
    marker = upright_marker(cache_dir, FILES_DIR)
    turn = not marker.exists()
    turned: dict[Path, bool] = {}
    removed = 0
    if not root.is_dir():
        return 0
    for folder, _dirs, files in os.walk(root, topdown=False):
        here = Path(folder)
        for name in files:
            if name.endswith(".tmp"):
                continue  # being rendered right now
            match = _SIZED.fullmatch(name)
            source = Path("/", here.relative_to(root), match["name"]) if match else None
            if source is None or not source.exists():
                (here / name).unlink(missing_ok=True)
                removed += 1
            elif turn and turned.setdefault(source, is_turned(source)):
                (here / name).unlink(missing_ok=True)
        if here != root and not any(here.iterdir()):
            here.rmdir()
    if turn:
        marker.touch()
    return removed


def remove_legacy_thumbnails(cache_dir: Path) -> int:
    """Delete thumbnails of the old flat layout (``<sha1>.webp`` in the cache root)."""
    if not cache_dir.is_dir():
        return 0
    removed = 0
    for entry in cache_dir.iterdir():
        if entry.is_file() and entry.suffix in {".webp", ".tmp"}:
            entry.unlink(missing_ok=True)
            removed += 1
    return removed


@contextmanager
def tolerant_decoding() -> Generator[None]:
    """Decode truncated files in Pillow's tolerant mode within the block (one at a time)."""
    with _mode.tolerant():
        yield


@contextmanager
def strict_decoding() -> Generator[None]:
    """Decode strictly within the block: a truncated file raises (never while a tolerant runs)."""
    with _mode.strict():
        yield
