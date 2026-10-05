"""Thumbnail generation and caching."""

import hashlib
from pathlib import Path

from PIL import Image

DEFAULT_SIZE = (256, 256)


def cache_key(image: Path, size: tuple[int, int]) -> str:
    """Return a stable cache key for ``image`` at ``size``."""
    stat = image.stat()
    raw = f"{image.resolve()}|{stat.st_mtime_ns}|{size[0]}x{size[1]}"
    return hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()


def get_thumbnail(image: Path, cache_dir: Path, size: tuple[int, int] = DEFAULT_SIZE) -> Path:
    """Return the cached thumbnail for ``image``, creating it if needed."""
    target = cache_dir / f"{cache_key(image, size)}.webp"
    if not target.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        with Image.open(image) as img:
            img.thumbnail(size)
            img.save(target, "WEBP")
    return target
