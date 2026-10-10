"""Translate the paths stored by Darktable into paths usable on this computer."""

import re
from pathlib import Path, PureWindowsPath

_DRIVE = re.compile(r"^([A-Za-z]):[\\/]")

#: ``(Darktable folder, local folder)`` pairs, see :func:`to_local`
type PathMap = tuple[tuple[str, Path], ...]


def windows_to_local(path: str, mount_root: Path = Path("/mnt")) -> Path:
    r"""Map ``D:\a\b`` to ``/mnt/d/a/b``; POSIX paths are returned unchanged.

    UNC paths (``\\server\share``) cannot be mapped generically and are returned as
    their POSIX-style spelling, which will usually not exist locally.
    """
    if match := _DRIVE.match(path):
        parts = PureWindowsPath(path).parts[1:]
        return mount_root.joinpath(match.group(1).lower(), *parts)
    if path.startswith("\\\\"):
        return Path(path.replace("\\", "/"))
    return Path(path)


def _is_windows(path: str) -> bool:
    return bool(_DRIVE.match(path)) or path.startswith("\\\\")


def to_local(path: str, path_map: PathMap = (), mount_root: Path = Path("/mnt")) -> Path:
    r"""Translate a Darktable path, first through ``path_map``, else :func:`windows_to_local`.

    ``path_map`` moves folders that live elsewhere on this computer than where Darktable
    saw them: ``(r"D:\fotos", Path("/daten"))`` maps ``D:\fotos\2025\a.jpg`` to
    ``/daten/2025/a.jpg``. The longest matching folder wins; only whole path components
    match, Windows folders case-insensitively and with either slash.
    """
    norm = path.replace("\\", "/")
    for old, target in sorted(path_map, key=lambda pair: len(pair[0]), reverse=True):
        prefix = old.replace("\\", "/").rstrip("/")
        head, rest = norm[: len(prefix)], norm[len(prefix) :]
        same = head.casefold() == prefix.casefold() if _is_windows(old) else head == prefix
        if same and (not rest or rest.startswith("/")):
            return target.joinpath(*(part for part in rest.split("/") if part))
    return windows_to_local(path, mount_root)
