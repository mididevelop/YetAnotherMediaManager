"""The trash folder's day folders: listing, expiry and deleting them for good.

Everything YAMM deletes is moved into ``<trash>/<date>/…`` (``<date>_2`` … where a name is
taken, :func:`~yamm.shared.media.move_group_to_trash`). Only folders named like that are
looked at here, whatever else lies in the trash folder; links are neither listed nor
followed. Their age comes from the name: a moved file keeps its old modification time.
"""

import json
import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Self

from yamm.shared.config import as_bool, resolve_path
from yamm.shared.logging import get_logger

log = get_logger(__name__)

DEFAULT_KEEP_DAYS = 30
DEFAULT_STATE_FILE = Path("var/trash.json")
_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})(?:_\d+)?")
#: files that could not be deleted are named up to this number
MAX_ERRORS = 50


@dataclass(frozen=True, slots=True)
class TrashOptions:
    """What the UI may change: whether old day folders are deleted by themselves, and when."""

    #: off by default: what the schedule deletes is gone for good
    auto: bool = False
    #: day folders older than this many days are deleted
    keep_days: int = DEFAULT_KEEP_DAYS


@dataclass(frozen=True, slots=True)
class TrashSettings:
    """``<Trash>`` config: default options and where the chosen ones are stored.

    The dataclass defaults are inert (no state file, no schedule), so apps built in tests
    never delete on their own; :meth:`from_config` enables both.
    """

    defaults: TrashOptions = field(default_factory=TrashOptions)
    #: JSON file with the options chosen in the UI (``None``: not persisted, no schedule)
    state_file: Path | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Read ``<Trash>``: ``AutoDelete`` (default off), ``KeepDays`` and ``StateFile``."""
        section: dict[str, Any] = config.get("Trash", {})
        keep_days = int(section.get("KeepDays", DEFAULT_KEEP_DAYS))
        if keep_days < 1:
            raise ValueError("<Trash> KeepDays must be at least 1")
        return cls(
            defaults=TrashOptions(
                auto=as_bool(section.get("AutoDelete"), default=False), keep_days=keep_days
            ),
            state_file=resolve_path(config, section.get("StateFile", DEFAULT_STATE_FILE)),
        )

    def options(self) -> TrashOptions:
        """Return the options chosen in the UI, or the configured defaults.

        An unreadable state file turns the schedule off: nothing is deleted on a guess.
        """
        if self.state_file is None or not self.state_file.is_file():
            return self.defaults
        try:
            stored = json.loads(self.state_file.read_text())
            auto, keep_days = stored["auto"], stored["keep_days"]
            if not isinstance(auto, bool) or not isinstance(keep_days, int) or keep_days < 1:
                raise ValueError("unexpected values")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("unreadable %s, the trash is not emptied: %s", self.state_file, exc)
            return TrashOptions(auto=False, keep_days=self.defaults.keep_days)
        return TrashOptions(auto, keep_days)

    def save_options(self, options: TrashOptions) -> None:
        """Persist ``options`` (no-op without a state file)."""
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(asdict(options), indent=2) + "\n")


@dataclass(frozen=True, slots=True)
class TrashDay:
    """One day folder of the trash."""

    path: Path
    day: date
    files: int
    size: int

    def age(self, today: date) -> int:
        """Return how many days ago its files were deleted."""
        return (today - self.day).days


def day_of(name: str) -> date | None:
    """Return the date of a day folder called ``name`` (``None``: not one of YAMM's)."""
    match = _DAY.fullmatch(name)
    if match is None:
        return None
    try:
        return date.fromisoformat(match[1])
    except ValueError:
        return None


def _measure(folder: Path) -> tuple[int, int]:
    """Count the files below ``folder`` and add up their sizes (blocking)."""
    files = size = 0
    for root, _, names in os.walk(folder):
        for name in names:
            files += 1
            try:
                size += (Path(root) / name).lstat().st_size
            except OSError:
                continue
    return files, size


def list_days(trash_dir: Path) -> list[TrashDay]:
    """Return the day folders of the trash, oldest first (blocking)."""
    try:
        entries = [p for p in trash_dir.iterdir() if p.is_dir() and not p.is_symlink()]
    except OSError:
        return []
    found = [(p, day) for p in entries if (day := day_of(p.name)) is not None]
    return [TrashDay(p, day, *_measure(p)) for p, day in sorted(found, key=lambda e: e[0].name)]


def expired(days: Iterable[TrashDay], keep_days: int, today: date) -> list[TrashDay]:
    """Return the day folders older than ``keep_days`` days."""
    return [d for d in days if d.age(today) > keep_days]


def unsafe_reason(trash_dir: Path, roots: Sequence[Path]) -> str | None:
    """Say why nothing may be deleted in ``trash_dir`` (``None``: it is fine).

    A media folder that is the trash folder or lies in it may have dated folders of its own.
    """
    trash = trash_dir.expanduser().resolve()
    for root in roots:
        if root.expanduser().resolve().is_relative_to(trash):
            return f"Der Medienordner {root} ist der Papierkorb oder liegt darin"
    return None


@dataclass(slots=True)
class TrashProgress:
    """Live state of emptying the trash."""

    total: int = 0
    done: int = 0
    #: bytes of the files deleted so far
    freed: int = 0
    #: the day folder being deleted
    current: str | None = None
    errors: list[str] = field(default_factory=list)

    def failed(self, path: Path, exc: OSError) -> None:
        """Note a file or folder that stays."""
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(f"{path}: {exc.strerror or exc}")


def delete_day(
    folder: Path, progress: TrashProgress, check: Callable[[], None] = lambda: None
) -> bool:
    """Delete a day folder for good (blocking); return whether it is gone.

    ``check`` may raise to stop between two files. What cannot be deleted stays and is
    noted in ``progress``. A link is removed, never what it points to.
    """
    if day_of(folder.name) is None or folder.is_symlink():
        raise ValueError(f"no day folder of the trash: {folder}")
    progress.current = folder.name
    for root, dirs, names in os.walk(folder, topdown=False):
        base = Path(root)
        for name in names:
            check()
            path = base / name
            try:
                size = path.lstat().st_size
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError as exc:
                progress.failed(path, exc)
                continue
            progress.done += 1
            progress.freed += size
        for name in dirs:
            _remove_dir(base / name, progress)
    _remove_dir(folder, progress)
    return not folder.exists()


def _remove_dir(path: Path, progress: TrashProgress) -> None:
    try:
        if path.is_symlink():
            path.unlink()
        else:
            path.rmdir()
    except FileNotFoundError:
        return
    except OSError as exc:
        progress.failed(path, exc)
