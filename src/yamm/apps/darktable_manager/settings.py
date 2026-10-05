"""Settings of the Darktable integration (``<Darktable>`` config section)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from yamm.apps.darktable_manager.library import DarktableFiles
from yamm.shared.config import resolve_path


@dataclass(frozen=True, slots=True)
class DarktableSettings:
    """Where Darktable's databases live and where snapshots are stored."""

    library: Path = Path("darktable/library.db")
    data: Path = Path("darktable/data.db")
    snapshot_dir: Path = Path("var/cache/darktable")

    @property
    def files(self) -> DarktableFiles:
        """Return the source database locations."""
        return DarktableFiles(self.library, self.data)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from ``<Darktable> Library / Data / SnapshotDir``.

        ``Data`` defaults to ``data.db`` next to ``Library``.
        """
        defaults = cls()
        section: dict[str, Any] = config.get("Darktable", {})
        library = resolve_path(config, section.get("Library", defaults.library))
        data = section.get("Data")
        return cls(
            library=library,
            data=resolve_path(config, data) if data else library.with_name("data.db"),
            snapshot_dir=resolve_path(config, section.get("SnapshotDir", defaults.snapshot_dir)),
        )
