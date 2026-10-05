"""Safe access to media files below configured root directories."""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from yamm.shared.files import ensure_dir, is_image


class PathNotAllowedError(PermissionError):
    """Raised when a requested path lies outside every allowed root."""


def resolve_allowed(raw: str | Path, roots: tuple[Path, ...]) -> Path:
    """Resolve ``raw`` (following symlinks) and ensure it lies below one of ``roots``."""
    path = Path(raw).expanduser().resolve()
    if not any(path.is_relative_to(root.expanduser().resolve()) for root in roots):
        raise PathNotAllowedError(f"path outside allowed roots: {path}")
    return path


def resolve_image(raw: str | Path, roots: tuple[Path, ...]) -> Path:
    """Like :func:`resolve_allowed`, additionally requiring an existing image file."""
    path = resolve_allowed(raw, roots)
    if not path.is_file() or not is_image(path):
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


def file_info(path: Path) -> FileInfo:
    """Read size, modification time and (header-only) image dimensions."""
    stat = path.stat()
    try:
        with Image.open(path) as img:
            width, height = img.size
    except UnidentifiedImageError, OSError:
        width = height = None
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
