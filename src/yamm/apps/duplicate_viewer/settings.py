"""Settings for the duplicate viewer, built from the ``<DuplicateViewer>`` config section."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.shared.config import resolve_path
from yamm.shared.database import DatabaseSettings
from yamm.shared.media import roots_from_config
from yamm.shared.media_api import MediaSettings


@dataclass(frozen=True, slots=True)
class DuplicateViewerSettings:
    """Runtime settings of the duplicate viewer app."""

    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = Path("var/cache/thumbnails")
    trash_dir: Path = Path("var/trash")
    host: str = "127.0.0.1"
    port: int = 8002

    @property
    def media(self) -> MediaSettings:
        """Return the settings of the shared media endpoints."""
        return MediaSettings(roots=self.roots, cache_dir=self.cache_dir)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the full YAMM config.

        Uses ``<Database>``, ``<Media> Root``, the top-level ``CacheDir`` and
        ``<DuplicateViewer>`` with ``TrashDir``, ``Host``, ``Port`` (and ``Root`` to override).
        """
        defaults = cls()
        section: dict[str, Any] = config.get("DuplicateViewer", {})
        cache_dir = config.get("CacheDir")
        return cls(
            database=DatabaseSettings.from_config(config.get("Database", {})),
            roots=roots_from_config(config, "DuplicateViewer"),
            cache_dir=resolve_path(config, cache_dir) / "thumbnails"
            if cache_dir
            else resolve_path(config, defaults.cache_dir),
            trash_dir=resolve_path(config, section.get("TrashDir", defaults.trash_dir)),
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
        )
