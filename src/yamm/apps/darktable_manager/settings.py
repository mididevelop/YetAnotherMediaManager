"""Settings of the Darktable integration (``<Darktable>`` config section)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from yamm.apps.darktable_manager.library import DarktableFiles
from yamm.apps.darktable_manager.paths import PathMap
from yamm.shared.config import PROJECT_ROOT, ConfigDict, ConfigError, resolve_path

#: defaults, relative to the config base (the project root without a config file)
DEFAULT_LIBRARY = Path("darktable/library.db")
DEFAULT_SNAPSHOT_DIR = Path("var/cache/darktable")


@dataclass(frozen=True, slots=True)
class DarktableSettings:
    """Where Darktable's databases live and where snapshots are stored."""

    library: Path = PROJECT_ROOT / DEFAULT_LIBRARY
    data: Path = PROJECT_ROOT / DEFAULT_LIBRARY.with_name("data.db")
    snapshot_dir: Path = PROJECT_ROOT / DEFAULT_SNAPSHOT_DIR
    #: Darktable folders that live elsewhere on this computer
    path_map: PathMap = ()

    @property
    def files(self) -> DarktableFiles:
        """Return the source database locations."""
        return DarktableFiles(self.library, self.data)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from ``<Darktable> Library / Data / SnapshotDir / PathMap``.

        ``Data`` defaults to ``data.db`` next to ``Library``.
        """
        section: dict[str, Any] = config.get("Darktable", {})
        library = resolve_path(config, section.get("Library", DEFAULT_LIBRARY))
        data = section.get("Data")
        return cls(
            library=library,
            data=resolve_path(config, data) if data else library.with_name("data.db"),
            snapshot_dir=resolve_path(config, section.get("SnapshotDir", DEFAULT_SNAPSHOT_DIR)),
            path_map=_path_map(config, section.get("PathMap", {})),
        )


def _path_map(config: ConfigDict, raw: object) -> PathMap:
    r"""Read ``PathMap``: Darktable folder → local folder.

    JSON: ``"PathMap": {"D:\\fotos": "/daten"}``; Apache style: a ``<PathMap>`` section
    with one ``"D:\fotos" /daten`` line per folder (quote the Windows folder).
    """
    if not isinstance(raw, dict):
        raise ConfigError("<Darktable> PathMap must map Darktable folders to local folders")
    return tuple((old, resolve_path(config, new)) for old, new in raw.items())
