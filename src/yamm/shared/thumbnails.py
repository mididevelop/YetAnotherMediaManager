"""Thumbnail generation and caching.

A truncated file (e.g. a JPEG whose end is missing) fails Pillow's normal decoding; it
is decoded again in Pillow's tolerant mode, which fills the missing part with grey, and
the result says so (``truncated``). Files Pillow cannot read at all raise.
"""

import hashlib
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFile

DEFAULT_SIZE = (256, 256)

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
    def strict(self) -> Iterator[None]:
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
    def tolerant(self) -> Iterator[None]:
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


def cache_key(image: Path, size: tuple[int, int]) -> str:
    """Return a stable cache key for ``image`` at ``size``."""
    stat = image.stat()
    raw = f"{image.resolve()}|{stat.st_mtime_ns}|{size[0]}x{size[1]}"
    return hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()


def is_truncated_error(exc: BaseException) -> bool:
    """Whether ``exc`` is Pillow's error for a file that ends too early."""
    return isinstance(exc, OSError) and TRUNCATED_MESSAGE in str(exc)


def _write(image: Path, tmp: Path, size: tuple[int, int]) -> None:
    with Image.open(image) as img:
        img.thumbnail(size)
        img.save(tmp, "WEBP")


def ensure_thumbnail(
    image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE
) -> Thumbnail:
    """Return the cached thumbnail for ``image``, creating it if needed.

    Raises Pillow's errors (``UnidentifiedImageError``, ``OSError``, ...) for files that
    cannot be read even in tolerant mode.
    """
    target = cache_dir / f"{cache_key(image, size)}.webp"
    if target.exists():
        return Thumbnail(target, created=False)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    truncated = False
    try:
        try:
            with _mode.strict():
                _write(image, tmp, size)
        except OSError as exc:
            if not is_truncated_error(exc):
                raise
            truncated = True
            with _mode.tolerant():
                _write(image, tmp, size)
        tmp.replace(target)  # atomic: parallel workers and requests never see half a file
    finally:
        tmp.unlink(missing_ok=True)
    return Thumbnail(target, created=True, truncated=truncated)


@contextmanager
def tolerant_decoding() -> Iterator[None]:
    """Decode truncated files in Pillow's tolerant mode within the block (one at a time)."""
    with _mode.tolerant():
        yield


def get_thumbnail(image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE) -> Path:
    """Return the cached thumbnail for ``image``, creating it if needed."""
    return ensure_thumbnail(image, cache_dir, size).path
