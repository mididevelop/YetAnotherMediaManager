"""Thumbnail generation and caching."""

import hashlib
import os
import threading
from pathlib import Path

from PIL import Image

DEFAULT_SIZE = (256, 256)


def cache_key(image: Path, size: tuple[int, int]) -> str:
    """Return a stable cache key for ``image`` at ``size``."""
    stat = image.stat()
    raw = f"{image.resolve()}|{stat.st_mtime_ns}|{size[0]}x{size[1]}"
    return hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()


def ensure_thumbnail(
    image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE
) -> tuple[Path, bool]:
    """Return the cached thumbnail for ``image`` and whether it had to be created."""
    target = cache_dir / f"{cache_key(image, size)}.webp"
    if target.exists():
        return target, False
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with Image.open(image) as img:
            img.thumbnail(size)
            img.save(tmp, "WEBP")
        tmp.replace(target)  # atomic: parallel workers and requests never see half a file
    finally:
        tmp.unlink(missing_ok=True)
    return target, True


def get_thumbnail(image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE) -> Path:
    """Return the cached thumbnail for ``image``, creating it if needed."""
    return ensure_thumbnail(image, cache_dir, size)[0]
