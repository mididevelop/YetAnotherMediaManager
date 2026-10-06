"""Settings for the thumbnail viewer, built from the ``<ThumbnailViewer>`` config section."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.config import PROJECT_ROOT, as_list, resolve_path
from yamm.shared.database import DatabaseSettings
from yamm.shared.links import AppLink
from yamm.shared.media import roots_from_config
from yamm.shared.media_api import MediaSettings

#: defaults, relative to the config base (the project root without a config file)
DEFAULT_CACHE_DIR = Path("var/cache/thumbnails")
DEFAULT_TRASH_DIR = Path("var/trash")


@dataclass(frozen=True, slots=True)
class ThumbnailViewerSettings:
    """Runtime settings of the thumbnail viewer app."""

    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = PROJECT_ROOT / DEFAULT_CACHE_DIR
    #: deleted images (and their sidecars) are moved here
    trash_dir: Path = PROJECT_ROOT / DEFAULT_TRASH_DIR
    host: str = "127.0.0.1"
    port: int = 8001
    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    darktable: DarktableSettings = field(default_factory=DarktableSettings)
    upscaler: UpscalerSettings = field(default_factory=UpscalerSettings)
    #: thumbnail sizes created in advance by the maintenance job
    pregen_sizes: tuple[int, ...] = (256,)
    #: threads of the maintenance job (``None``: half of the CPUs)
    maintenance_workers: int | None = None
    #: the duplicate viewer, for "scan for duplicates" links
    duplicate_viewer: AppLink = field(default_factory=lambda: AppLink(port=8002))

    @property
    def media(self) -> MediaSettings:
        """Return the settings of the shared media endpoints.

        The upscaler's output folder is browsable too (listed once it exists).
        """
        roots = self.roots
        if self.upscaler.output_dir not in roots:
            roots = (*roots, self.upscaler.output_dir)
        return MediaSettings(roots=roots, cache_dir=self.cache_dir)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from ``<Media>``, ``CacheDir`` and the app sections.

        Reads ``<Database>``, ``<Darktable>`` and ``<Upscaler>``; ``<ThumbnailViewer>``
        provides ``Host``, ``Port``, ``PregenSizes``, ``MaintenanceWorkers``,
        ``DuplicateViewerUrl`` (default: this host with ``<DuplicateViewer> Port``),
        ``TrashDir`` (default: the duplicate viewer's) and optionally its own ``Root``.
        """
        defaults = cls()
        section: dict[str, Any] = config.get("ThumbnailViewer", {})
        cache_dir = config.get("CacheDir")
        return cls(
            roots=roots_from_config(config, "ThumbnailViewer"),
            cache_dir=resolve_path(config, cache_dir) / "thumbnails"
            if cache_dir
            else resolve_path(config, DEFAULT_CACHE_DIR),
            trash_dir=resolve_path(
                config,
                section.get("TrashDir")
                or config.get("DuplicateViewer", {}).get("TrashDir")
                or DEFAULT_TRASH_DIR,
            ),
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
            database=DatabaseSettings.from_config(config.get("Database", {})),
            darktable=DarktableSettings.from_config(config),
            upscaler=UpscalerSettings.from_config(config),
            pregen_sizes=tuple(
                int(size)
                for value in as_list(section.get("PregenSizes"))
                for size in str(value).split()
            )
            or defaults.pregen_sizes,
            maintenance_workers=int(w) if (w := section.get("MaintenanceWorkers")) else None,
            duplicate_viewer=AppLink.from_config(
                config, "DuplicateViewer", 8002, "DuplicateViewerUrl", own="ThumbnailViewer"
            ),
        )
