"""File and directory helpers."""

from collections.abc import Iterator
from pathlib import Path

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif"})
VIDEO_SUFFIXES = frozenset(
    {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".mpg", ".mpeg"}
)
MEDIA_SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES


def ensure_dir(path: Path) -> Path:
    """Create ``path`` (including parents) if missing and return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_image(path: Path) -> bool:
    """Return whether ``path`` has a known image file suffix."""
    return path.suffix.lower() in IMAGE_SUFFIXES


def is_video(path: Path) -> bool:
    """Return whether ``path`` has a known video file suffix."""
    return path.suffix.lower() in VIDEO_SUFFIXES


def is_media(path: Path) -> bool:
    """Return whether ``path`` is an image or a video by its file suffix."""
    return path.suffix.lower() in MEDIA_SUFFIXES


def iter_images(root: Path, *, recursive: bool = True) -> Iterator[Path]:
    """Yield image files below ``root`` in sorted order."""
    pattern = "**/*" if recursive else "*"
    yield from (p for p in sorted(root.glob(pattern)) if p.is_file() and is_image(p))


def iter_media(root: Path, *, recursive: bool = True) -> Iterator[Path]:
    """Yield image and video files below ``root`` in sorted order."""
    pattern = "**/*" if recursive else "*"
    yield from (p for p in sorted(root.glob(pattern)) if p.is_file() and is_media(p))
