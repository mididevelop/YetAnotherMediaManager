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
#: camera RAW files (:mod:`.raw`): media only where the caller allows them (``raw=True``)
RAW_SUFFIXES = frozenset(
    {
        *(".cr2", ".cr3", ".crw"),  # Canon
        *(".nef", ".nrw"),  # Nikon
        *(".arw", ".srf", ".sr2"),  # Sony
        ".raf",  # Fujifilm
        ".orf",  # Olympus / OM System
        *(".rw2", ".rwl"),  # Panasonic, Leica
        ".pef",  # Pentax
        ".srw",  # Samsung
        ".dng",  # Adobe and many makers
        *(".3fr", ".fff", ".iiq"),  # Hasselblad, Phase One
    }
)
MEDIA_SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES | PDF_SUFFIXES
#: images browsers cannot show: the lightbox gets a rendered copy (display copy)
RENDERED_SUFFIXES = frozenset({".psd", ".tif", ".tiff"}) | RAW_SUFFIXES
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


def is_raw(path: Path) -> bool:
    """Return whether ``path`` is a camera RAW file by its file suffix."""
    return path.suffix.lower() in RAW_SUFFIXES


def is_psd(path: Path) -> bool:
    """Return whether ``path`` is a Photoshop document by its file suffix."""
    return path.suffix.lower() == ".psd"


def needs_rendering(path: Path) -> bool:
    """Return whether browsers cannot show the image ``path`` as it is (PSD, TIFF, RAW)."""
    return path.suffix.lower() in RENDERED_SUFFIXES


def is_upscalable(path: Path) -> bool:
    """Return whether the upscaler can read ``path`` (an image other than PSD)."""
    return path.suffix.lower() in UPSCALABLE_SUFFIXES


def is_media(path: Path, *, raw: bool = False) -> bool:
    """Return whether ``path`` is an image, a video or a PDF by its file suffix.

    Camera RAW files count only with ``raw`` (catalogs with the feature ``raw`` and the
    ``raw`` extra installed).
    """
    suffix = path.suffix.lower()
    return suffix in MEDIA_SUFFIXES or (raw and suffix in RAW_SUFFIXES)


def iter_images(root: Path, *, recursive: bool = True) -> Iterator[Path]:
    """Yield image files below ``root`` in sorted order."""
    pattern = "**/*" if recursive else "*"
    yield from (p for p in sorted(root.glob(pattern)) if p.is_file() and is_image(p))


def iter_media(
    root: Path,
    *,
    recursive: bool = True,
    check: Callable[[], None] | None = None,
    raw: bool = False,
) -> Iterator[Path]:
    """Yield image, video and PDF files (with ``raw`` also RAW files) below ``root``, sorted.

    ``check`` is called for every entry found (e.g. :meth:`CancelToken.check`, raising to
    stop a long walk).
    """
    pattern = "**/*" if recursive else "*"
    found = []
    for path in root.glob(pattern):
        if check is not None:
            check()
        if is_media(path, raw=raw) and path.is_file():
            found.append(path)
    yield from sorted(found)
