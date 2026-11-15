"""File and directory helpers."""

from collections.abc import Callable, Iterator
from pathlib import Path

IMAGE_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".psd"}
)
VIDEO_SUFFIXES = frozenset(
    {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".mpg", ".mpeg"}
)
#: documents: the first page is the thumbnail, the browser shows the file itself
PDF_SUFFIXES = frozenset({".pdf"})
MEDIA_SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES | PDF_SUFFIXES
#: images browsers cannot show: the lightbox gets a rendered JPEG copy (:mod:`.display`)
RENDERED_SUFFIXES = frozenset({".psd", ".tif", ".tiff"})
#: images the upscaler (Upscayl / ncnn-vulkan) can read
UPSCALABLE_SUFFIXES = IMAGE_SUFFIXES - {".psd"}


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


def is_pdf(path: Path) -> bool:
    """Return whether ``path`` is a PDF document by its file suffix."""
    return path.suffix.lower() in PDF_SUFFIXES


def is_psd(path: Path) -> bool:
    """Return whether ``path`` is a Photoshop document by its file suffix."""
    return path.suffix.lower() == ".psd"


def needs_rendering(path: Path) -> bool:
    """Return whether browsers cannot show the image ``path`` as it is (PSD, TIFF)."""
    return path.suffix.lower() in RENDERED_SUFFIXES


def is_upscalable(path: Path) -> bool:
    """Return whether the upscaler can read ``path`` (an image other than PSD)."""
    return path.suffix.lower() in UPSCALABLE_SUFFIXES


def is_media(path: Path) -> bool:
    """Return whether ``path`` is an image, a video or a PDF by its file suffix."""
    return path.suffix.lower() in MEDIA_SUFFIXES


def iter_images(root: Path, *, recursive: bool = True) -> Iterator[Path]:
    """Yield image files below ``root`` in sorted order."""
    pattern = "**/*" if recursive else "*"
    yield from (p for p in sorted(root.glob(pattern)) if p.is_file() and is_image(p))


def iter_media(
    root: Path, *, recursive: bool = True, check: Callable[[], None] | None = None
) -> Iterator[Path]:
    """Yield image, video and PDF files below ``root`` in sorted order.

    ``check`` is called for every entry found (e.g. :meth:`CancelToken.check`, raising to
    stop a long walk).
    """
    pattern = "**/*" if recursive else "*"
    found = []
    for path in root.glob(pattern):
        if check is not None:
            check()
        if is_media(path) and path.is_file():
            found.append(path)
    yield from sorted(found)
