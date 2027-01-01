"""Settings for the thumbnail viewer, built from the ``<ThumbnailViewer>`` config section."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.backup import BackupSettings
from yamm.shared.catalogs import CatalogSettings, catalog_database
from yamm.shared.config import PROJECT_ROOT, as_bool, as_list, resolve_path
from yamm.shared.database import DatabaseSettings
from yamm.shared.db_maintenance import MaintenanceOptions
from yamm.shared.geonames import GpsSettings
from yamm.shared.media import roots_from_config
from yamm.shared.media_api import MediaSettings
from yamm.shared.trash import TrashSettings

#: defaults, relative to the config base (the project root without a config file)
DEFAULT_CACHE_DIR = Path("var/cache/thumbnails")
DEFAULT_TRASH_DIR = Path("var/trash")
DEFAULT_WATCH_MINUTES = 10
DEFAULT_JOB_KEEP_DAYS = 30


@dataclass(frozen=True, slots=True)
class ThumbnailViewerSettings:
    """Runtime settings of the thumbnail viewer app."""

    roots: tuple[Path, ...] = (Path.home(),)
    cache_dir: Path = PROJECT_ROOT / DEFAULT_CACHE_DIR
    #: deleted images (and their sidecars) are moved here
    trash_dir: Path = PROJECT_ROOT / DEFAULT_TRASH_DIR
    #: deleting old trash for good (scheduled only when built from the config)
    trash: TrashSettings = field(default_factory=TrashSettings)
    host: str = "127.0.0.1"
    port: int = 8001
    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    #: where the catalogs live (``None``: only ``database``, no switching)
    catalogs: CatalogSettings | None = None
    darktable: DarktableSettings = field(default_factory=DarktableSettings)
    upscaler: UpscalerSettings = field(default_factory=UpscalerSettings)
    #: database backups (scheduled only when built from the config)
    backup: BackupSettings = field(default_factory=BackupSettings)
    #: thumbnail sizes created in advance by the maintenance job
    pregen_sizes: tuple[int, ...] = (256,)
    #: threads of the maintenance job (``None``: half of the CPUs)
    maintenance_workers: int | None = None
    #: login asked for every request (HTTP Basic); ``None``: no password (local use)
    user: str = "yamm"
    password: str | None = None
    #: analyse new catalog images for the similar-image search after each check job
    #: (needs the ``ml`` extra; on only when built from the config)
    auto_analyse: bool = False
    #: the CNN reads the images' cached thumbnails (first of ``pregen_sizes``) instead of
    #: the files (on only when built from the config)
    analyse_thumbnails: bool = False
    #: semantic search (model, analysis after imports)
    search: SearchSettings = field(default_factory=SearchSettings)
    #: image captioner (model, language)
    captions: CaptionSettings = field(default_factory=CaptionSettings)
    #: experimental: joining GIF snippets (``<GifJoin> Enabled``, off by default)
    gifjoin: bool = False
    #: minutes between two checks of the watched folders; 0: only on demand (the
    #: config's default is :data:`DEFAULT_WATCH_MINUTES`)
    watch_minutes: int = 0
    #: finished jobs older than this many days are deleted at the start; 0 keeps them
    #: (the config's default is :data:`DEFAULT_JOB_KEEP_DAYS`)
    job_keep_days: int = 0
    #: run each catalog's scheduled maintenance (``<Maintenance> Enabled``; on only when
    #: built from the config)
    maintenance: bool = False
    #: grace period of removed images' embeddings, HNSW rebuild threshold and memory
    #: (``<Maintenance> PruneAfterDays``, ``ReindexThreshold``, ``ReindexMemory``)
    maintenance_options: MaintenanceOptions = field(default_factory=MaintenanceOptions)
    #: map tiles and place names (``<Gps>``)
    gps: GpsSettings = field(default_factory=GpsSettings)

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

        Reads ``<Database>`` (the catalog in use), ``<Darktable>``, ``<Upscaler>``, ``<Backup>``
        ``<Duplicates> AutoAnalyse`` and ``FromThumbnails`` (both default on) and
        ``<Search>`` (see :class:`~yamm.apps.semantic_search.settings.SearchSettings`),
        ``<Captions>`` (see :class:`~yamm.apps.captioner.settings.CaptionSettings`),
        ``<GifJoin> Enabled`` (experimental, default off),
        ``<Watch> IntervalMinutes`` (folder watch, 0: only on demand),
        ``<Jobs> KeepDays`` (finished jobs kept in the database, 0: for ever),
        ``<Trash>`` (see :class:`~yamm.shared.trash.TrashSettings`),
        ``<Maintenance> Enabled`` (scheduled database maintenance, default on),
        ``PruneAfterDays``, ``ReindexThreshold`` and ``ReindexMemory`` (see
        :class:`~yamm.shared.db_maintenance.MaintenanceOptions`), ``<Gps>`` (see
        :class:`~yamm.shared.geonames.GpsSettings`);
        ``<ThumbnailViewer>`` provides ``Host``, ``Port``, ``PregenSizes``,
        ``MaintenanceWorkers``, ``User`` and ``Password`` (login, see
        :mod:`~yamm.apps.thumbnail_viewer.auth`), ``TrashDir`` (default: the old
        ``<DuplicateViewer> TrashDir``) and optionally its own ``Root``.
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
            trash=TrashSettings.from_config(config),
            host=str(section.get("Host", defaults.host)),
            port=int(section.get("Port", defaults.port)),
            database=catalog_database(config),
            catalogs=CatalogSettings.from_config(config),
            darktable=DarktableSettings.from_config(config),
            upscaler=UpscalerSettings.from_config(config),
            backup=BackupSettings.from_config(config),
            pregen_sizes=tuple(
                int(size)
                for value in as_list(section.get("PregenSizes"))
                for size in str(value).split()
            )
            or defaults.pregen_sizes,
            maintenance_workers=int(w) if (w := section.get("MaintenanceWorkers")) else None,
            user=str(section.get("User", defaults.user)),
            password=str(pw) if (pw := section.get("Password")) else None,
            auto_analyse=as_bool(config.get("Duplicates", {}).get("AutoAnalyse"), default=True),
            analyse_thumbnails=as_bool(
                config.get("Duplicates", {}).get("FromThumbnails"), default=True
            ),
            search=SearchSettings.from_config(config),
            captions=CaptionSettings.from_config(config),
            gifjoin=as_bool(config.get("GifJoin", {}).get("Enabled"), default=False),
            watch_minutes=int(
                config.get("Watch", {}).get("IntervalMinutes", DEFAULT_WATCH_MINUTES)
            ),
            job_keep_days=int(config.get("Jobs", {}).get("KeepDays", DEFAULT_JOB_KEEP_DAYS)),
            maintenance=as_bool(config.get("Maintenance", {}).get("Enabled"), default=True),
            maintenance_options=MaintenanceOptions.from_config(config),
            gps=GpsSettings.from_config(config),
        )
