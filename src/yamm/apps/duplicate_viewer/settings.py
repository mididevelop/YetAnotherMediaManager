"""Settings for the duplicate viewer, built from the ``<DuplicateViewer>`` config section."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.shared.config import as_list
from yamm.shared.database import DatabaseSettings


@dataclass(frozen=True, slots=True)
class DuplicateViewerSettings:
    """Runtime settings of the duplicate viewer app."""

    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = Path("var/cache/thumbnails")
    trash_dir: Path = Path("var/trash")
    host: str = "127.0.0.1"
    port: int = 8002

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the full YAMM config.

        Uses ``<Database>``, the top-level ``CacheDir`` and ``<DuplicateViewer>`` with
        ``Root`` (repeatable), ``TrashDir``, ``Host`` and ``Port``.
        """
        defaults = cls()
        section: dict[str, Any] = config.get("DuplicateViewer", {})
        roots = tuple(Path(r).expanduser() for r in as_list(section.get("Root")))
        cache_dir = config.get("CacheDir")
        return cls(
            database=DatabaseSettings.from_config(config.get("Database", {})),
            roots=roots or defaults.roots,
            cache_dir=Path(cache_dir) / "thumbnails" if cache_dir else defaults.cache_dir,
            trash_dir=Path(section.get("TrashDir", defaults.trash_dir)).expanduser(),
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
        )
