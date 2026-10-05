"""Translate the Windows paths stored by Darktable into paths usable under WSL."""

import re
from pathlib import Path, PureWindowsPath

_DRIVE = re.compile(r"^([A-Za-z]):[\\/]")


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
