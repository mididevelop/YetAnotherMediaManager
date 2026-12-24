"""Safe access to media files below configured root directories."""

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from yamm.shared.config import as_list, resolve_path
from yamm.shared.files import ensure_dir, is_media, is_pdf, is_raw, is_video
from yamm.shared.pdf import first_page
from yamm.shared.raw import raw_picture, read_raw
from yamm.shared.video import poster_frame, probe


class PathNotAllowedError(PermissionError):
    """Raised when a requested path lies outside every allowed root."""


def resolve_allowed(raw: str | Path, roots: tuple[Path, ...]) -> Path:
    """Resolve ``raw`` (following symlinks) and ensure it lies below one of ``roots``."""
    path = Path(raw).expanduser().resolve()
    if not any(path.is_relative_to(root.expanduser().resolve()) for root in roots):
        raise PathNotAllowedError(f"path outside allowed roots: {path}")
    return path


def resolve_image(value: str | Path, roots: tuple[Path, ...], *, raw: bool = False) -> Path:
    """Like :func:`resolve_allowed`, additionally requiring an existing media file.

    RAW files count with ``raw``.
    """
    path = resolve_allowed(value, roots)
    if not path.is_file() or not is_media(path, raw=raw):
        raise FileNotFoundError(f"no image file: {path}")
    return path


@dataclass(frozen=True, slots=True)
class FileInfo:
    """Basic metadata of an image file."""

    path: Path
    size: int
    width: int | None
    height: int | None
    modified: datetime

    @property
    def pixels(self) -> int:
        """Return the pixel count (0 if unknown)."""
        return (self.width or 0) * (self.height or 0)


def open_picture(path: Path, min_size: int = 0, poster: float | None = None) -> Image.Image:
    """Open the picture of any media file: Pillow, a RAW preview, a poster frame, a page.

    Images come lazily from Pillow (``draft`` still works; turn them upright by their
    EXIF orientation); the other pictures are decoded already and stand upright. For RAW
    files ``min_size`` is the smallest embedded preview to use (else it is developed); for
    videos ``poster`` is the second of the poster frame chosen by hand. Raises ``OSError``
    (or Pillow's errors) if the file cannot be read. Use the result in a ``with`` block.
    """
    if is_video(path):
        return poster_frame(path, poster)
    if is_pdf(path):
        return first_page(path)
    if is_raw(path):
        return raw_picture(path, min_size)
    return Image.open(path)


def file_info(path: Path) -> FileInfo:
    """Read size, modification time and (header-only) image dimensions."""
    stat = path.stat()
    width = height = None
    if is_video(path):
        try:
            meta = probe(path)
        except OSError:
            pass
        else:
            width, height = meta.width, meta.height
    elif is_raw(path):
        try:
            info = read_raw(path)
        except OSError:
            pass
        else:
            width, height = info.width, info.height
    else:
        try:
            with Image.open(path) as img:
                width, height = img.size
        except UnidentifiedImageError, OSError:
            pass
    return FileInfo(path, stat.st_size, width, height, datetime.fromtimestamp(stat.st_mtime))


def move_to_trash(path: Path, trash_dir: Path) -> Path:
    """Move ``path`` into a dated folder below ``trash_dir`` without overwriting anything."""
    target_dir = ensure_dir(trash_dir / datetime.now().strftime("%Y-%m-%d"))
    target = target_dir / path.name
    counter = 1
    while target.exists():
        target = target_dir / f"{path.stem}_{counter}{path.suffix}"
        counter += 1
    shutil.move(path, target)
    return target


def move_group_to_trash(files: Sequence[Path], trash_dir: Path) -> dict[Path, Path]:
    """Move related files (an image and its sidecars) into the trash, keeping their paths.

    Targets are ``trash_dir/<date>/<original absolute path>``, so names stay intact and a
    file can be restored by moving it back; if any target exists, the whole group goes to
    ``<date>_2``, ``<date>_3`` … Returns ``source → target`` of the moved files; on an
    error the files moved so far stay in the trash and the error is raised.
    """
    day = datetime.now().strftime("%Y-%m-%d")

    def target(base: Path, file: Path) -> Path:
        absolute = file.absolute()
        return base / absolute.relative_to(absolute.anchor)

    base, counter = trash_dir / day, 1
    while any(target(base, f).exists() for f in files):
        counter += 1
        base = trash_dir / f"{day}_{counter}"
    moved: dict[Path, Path] = {}
    for file in files:
        destination = target(base, file)
        ensure_dir(destination.parent)
        shutil.move(file, destination)
        moved[file] = destination
    return moved


def roots_from_config(config: dict[str, Any], section: str) -> tuple[Path, ...]:
    """Return media roots: ``<section> Root`` if given, else ``<Media> Root``, else ``~``.

    ``Root`` may be repeated to allow several folders.
    """
    for name in (section, "Media"):
        if roots := as_list(config.get(name, {}).get("Root")):
            return tuple(resolve_path(config, r) for r in roots)
    return (Path.home(),)


@dataclass(frozen=True, slots=True)
class DirEntry:
    """A directory shown in the folder picker."""

    path: Path
    name: str
    image_count: int
    has_children: bool


def _visible_dirs(path: Path) -> list[Path]:
    """Return non-hidden, readable subdirectories of ``path`` sorted by name."""
    try:
        children = [p for p in path.iterdir() if not p.name.startswith(".") and p.is_dir()]
    except OSError:
        return []
    return sorted(children, key=lambda p: p.name.casefold())


def describe_dir(path: Path, name: str | None = None, *, raw: bool = False) -> DirEntry:
    """Count direct images and check for subdirectories with a single directory scan.

    RAW files count with ``raw``.
    """
    image_count = 0
    has_children = False
    try:
        for entry in path.iterdir():
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                has_children = True
            elif is_media(entry, raw=raw):
                image_count += 1
    except OSError:
        pass
    return DirEntry(path, name or path.name, image_count, has_children)


def list_dirs(path: Path, *, raw: bool = False) -> list[DirEntry]:
    """Describe the visible subdirectories of ``path`` (RAW files count with ``raw``)."""
    return [describe_dir(child, raw=raw) for child in _visible_dirs(path)]


def list_images(path: Path, *, raw: bool = False) -> list[Path]:
    """Return media files directly inside ``path`` sorted by name (with ``raw`` RAW too)."""
    try:
        files = [p for p in path.iterdir() if p.is_file() and is_media(p, raw=raw)]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.casefold())


def in_container() -> bool:
    """Whether this process runs in a Docker container (folders must be mounted)."""
    return Path("/.dockerenv").exists()
