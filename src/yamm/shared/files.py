"""File and directory helpers."""

import stat
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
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
#: start of the temporary names renaming files gives them for a moment (``renaming.py``)
RENAME_PREFIX = ".yamm-rename-"
#: images browsers cannot show: the lightbox gets a rendered copy (display copy)
RENDERED_SUFFIXES = frozenset({".psd", ".tif", ".tiff"}) | RAW_SUFFIXES
#: images the upscaler (Upscayl / ncnn-vulkan) can read
UPSCALABLE_SUFFIXES = IMAGE_SUFFIXES - {".psd"}

#: threads asking for file sizes and times: they only wait for the drive, so more than
#: there are CPUs pays off on slow ones (a Windows drive in WSL, a network share; 16 were
#: no faster)
_STAT_WORKERS = 8
#: files asked for between two looks whether to stop
_STAT_CHUNK = 500


def ensure_dir(path: Path) -> Path:
    """Create ``path`` (including parents) if missing and return it."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def _file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def file_sizes(paths: Iterable[Path]) -> dict[Path, int]:
    """Return the sizes of the files that exist, several asked for at once (blocking)."""
    wanted = list(dict.fromkeys(paths))
    if len(wanted) < 2:
        sizes = [_file_size(path) for path in wanted]
    else:
        with ThreadPoolExecutor(min(_STAT_WORKERS, len(wanted)), "yamm-file-sizes") as pool:
            sizes = list(pool.map(_file_size, wanted))
    return {path: size for path, size in zip(wanted, sizes, strict=True) if size is not None}


def _file_time(path: Path) -> float | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_mtime if stat.S_ISREG(found.st_mode) else None


def file_times(paths: Iterable[Path], check: Callable[[], None] | None = None) -> dict[Path, float]:
    """Return when the files that exist were changed, several asked for at once (blocking).

    ``check`` is called between the files (e.g. :meth:`CancelToken.check`, raising to stop).
    """
    wanted = list(dict.fromkeys(paths))
    times: dict[Path, float] = {}
    with ThreadPoolExecutor(_STAT_WORKERS, "yamm-file-times") as pool:
        for chunk in batched(wanted, _STAT_CHUNK, strict=False):
            if check is not None:
                check()
            found = zip(chunk, pool.map(_file_time, chunk), strict=True)
            times.update({path: time for path, time in found if time is not None})
    return times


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
    ``raw`` extra installed). A file renaming has parked on a temporary name
    (:data:`RENAME_PREFIX`) never counts, so imports and the folder watch skip it.
    """
    if path.name.startswith(RENAME_PREFIX):
        return False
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
