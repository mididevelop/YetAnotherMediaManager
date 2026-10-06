"""Settings for the duplicate viewer, built from the ``<DuplicateViewer>`` config section."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.shared.config import PROJECT_ROOT, resolve_path
from yamm.shared.database import DatabaseSettings
from yamm.shared.links import AppLink
from yamm.shared.media import roots_from_config
from yamm.shared.media_api import MediaSettings

#: defaults, relative to the config base (the project root without a config file)
DEFAULT_CACHE_DIR = Path("var/cache/thumbnails")
DEFAULT_TRASH_DIR = Path("var/trash")


@dataclass(frozen=True, slots=True)
class DuplicateViewerSettings:
    """Runtime settings of the duplicate viewer app."""

    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = PROJECT_ROOT / DEFAULT_CACHE_DIR
    trash_dir: Path = PROJECT_ROOT / DEFAULT_TRASH_DIR
    host: str = "127.0.0.1"
    port: int = 8002
    #: the thumbnail viewer, for "show in catalog" links
    thumbnail_viewer: AppLink = field(default_factory=lambda: AppLink(port=8001))

    @property
    def media(self) -> MediaSettings:
        """Return the settings of the shared media endpoints."""
        return MediaSettings(roots=self.roots, cache_dir=self.cache_dir)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the full YAMM config.

        Uses ``<Database>``, ``<Media> Root``, the top-level ``CacheDir`` and
        ``<DuplicateViewer>`` with ``TrashDir``, ``Host``, ``Port``, ``ThumbnailViewerUrl``
        (default: this host with ``<ThumbnailViewer> Port``) and ``Root`` to override.
        """
        defaults = cls()
        section: dict[str, Any] = config.get("DuplicateViewer", {})
        cache_dir = config.get("CacheDir")
        return cls(
            database=DatabaseSettings.from_config(config.get("Database", {})),
            roots=roots_from_config(config, "DuplicateViewer"),
            cache_dir=resolve_path(config, cache_dir) / "thumbnails"
            if cache_dir
            else resolve_path(config, DEFAULT_CACHE_DIR),
            trash_dir=resolve_path(config, section.get("TrashDir", DEFAULT_TRASH_DIR)),
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
            thumbnail_viewer=AppLink.from_config(
                config, "ThumbnailViewer", 8001, "ThumbnailViewerUrl", own="DuplicateViewer"
            ),
        )
