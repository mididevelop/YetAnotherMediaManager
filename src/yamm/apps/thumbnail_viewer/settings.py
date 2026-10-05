"""Settings for the thumbnail viewer, built from the ``<ThumbnailViewer>`` config section."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from yamm.shared.media import roots_from_config
from yamm.shared.media_api import MediaSettings


@dataclass(frozen=True, slots=True)
class ThumbnailViewerSettings:
    """Runtime settings of the thumbnail viewer app."""

    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = Path("var/cache/thumbnails")
    host: str = "127.0.0.1"
    port: int = 8001

    @property
    def media(self) -> MediaSettings:
        """Return the settings of the shared media endpoints."""
        return MediaSettings(roots=self.roots, cache_dir=self.cache_dir)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from ``<Media> Root``, ``CacheDir`` and ``<ThumbnailViewer>``."""
        defaults = cls()
        section: dict[str, Any] = config.get("ThumbnailViewer", {})
        cache_dir = config.get("CacheDir")
        return cls(
            roots=roots_from_config(config, "ThumbnailViewer"),
            cache_dir=Path(cache_dir) / "thumbnails" if cache_dir else defaults.cache_dir,
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
        )
