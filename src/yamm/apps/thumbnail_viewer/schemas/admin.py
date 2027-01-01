"""Administration: catalogs, backups, the status page and the "Über YAMM" dialog."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.schemas.folders import UnreachableFolderOut
from yamm.apps.thumbnail_viewer.schemas.jobs import JobOut
from yamm.shared.catalog_profile import DEFAULT_KIND, CatalogKind, Feature


class CatalogStatsOut(BaseModel):
    """Catalog size, last sync and the running sync job (if any)."""

    images: int
    tags: int
    last_synced: datetime | None
    darktable_library: str
    missing: int = 0
    #: present images whose file is truncated or unreadable
    damaged: int = 0
    #: folders that cannot be reached at all (drive not connected, not mounted)
    unreachable: list[UnreachableFolderOut] = Field(default_factory=list)
    #: the server runs in a container (unreachable folders must be mounted there)
    in_container: bool = False
    #: the semantic search can encode search texts (the ``clip`` extra is installed)
    semantic_search: bool = False
    #: videos can be imported (the ``video`` extra is installed)
    video: bool = False
    #: camera RAW files can be read (the ``raw`` extra is installed)
    raw: bool = False


class BackupOptionsIn(BaseModel):
    """Backup options chosen in the UI."""

    directory: str = Field(min_length=1)
    keep: int = Field(ge=1, le=1000)
    #: hours between scheduled backups; 0 disables the schedule
    interval_hours: int = Field(ge=0, le=24 * 365)
    embeddings: bool = True


class BackupOptionsOut(BaseModel):
    """Backup options in effect."""

    directory: str
    keep: int
    interval_hours: int
    embeddings: bool


class BackupFileOut(BaseModel):
    """An existing backup archive."""

    name: str
    size: int
    created: datetime
    #: YAMM version that wrote it; ``None`` for backups made before versions were stored
    yamm_version: str | None = None
    #: this YAMM can restore it (``False``: written by a newer YAMM)
    restorable: bool = True
    #: why (or why not), e.g. "older schema, migrated to this YAMM (0.3.0)"
    restore_note: str = ""
    #: "list": readable (checked when written); "restore": restored for a test; ``None``: unknown
    verified: str | None = None
    verified_at: datetime | None = None


class BackupStateOut(BaseModel):
    """Options, existing backups (newest first) and the latest backup job.

    ``persisted`` is false when options cannot be saved (no state file configured).
    """

    options: BackupOptionsOut
    backups: list[BackupFileOut]
    job: JobOut | None
    persisted: bool
    #: newest test restore (kind ``backup_verify``)
    verify_job: JobOut | None = None


class TrashOptionsModel(BaseModel):
    """Whether old day folders of the trash are deleted by themselves, and when."""

    auto: bool
    keep_days: int = Field(ge=1, le=3650)


class TrashDayOut(BaseModel):
    """A day folder of the trash; ``age`` in days."""

    name: str
    age: int
    files: int
    size: int


class TrashStateOut(BaseModel):
    """The trash folder: options, day folders (oldest first) and the latest job."""

    directory: str
    options: TrashOptionsModel
    days: list[TrashDayOut]
    job: JobOut | None
    #: ``False``: the options cannot be saved and nothing is deleted by itself
    persisted: bool
    #: why nothing may be deleted here (``None``: it may)
    blocked: str | None = None


class TrashEmptyIn(BaseModel):
    """The day folders to delete for good."""

    folders: list[str] = Field(min_length=1, max_length=10_000)


class CheckOut(BaseModel):
    """One check of the status page."""

    key: str
    label: str
    #: ``ok``, ``warn``, ``error`` or ``off`` (not configured)
    level: str
    detail: str


class CatalogSizeOut(BaseModel):
    """Size of one catalog's database (status page)."""

    database: str
    name: str
    bytes: int
    #: the catalog this server shows
    active: bool


class TableSizeOut(BaseModel):
    """Size of one table of the active catalog (status page)."""

    name: str
    #: table, indexes and TOAST
    total_bytes: int
    index_bytes: int
    #: the planner's estimate (0: never analysed)
    rows: int


class StorageOut(BaseModel):
    """Sizes of the catalogs and of the active catalog's tables (largest first)."""

    catalogs: list[CatalogSizeOut]
    tables: list[TableSizeOut]


class StatusOut(BaseModel):
    """Health of the installation (``/api/status``)."""

    version: str
    catalog: str
    #: the worst level among the checks
    level: str
    checked_at: datetime
    checks: list[CheckOut]
    #: ``None``: the sizes could not be read
    storage: StorageOut | None = None


class BackupDirsOut(BaseModel):
    """Sub-folders of ``path`` (folder chooser of the backup target)."""

    path: str
    parent: str | None
    dirs: list[str]


class CatalogOut(BaseModel):
    """A catalog (one database): name, colour, type, file protection."""

    database: str
    name: str
    color: str | None
    #: the catalog type: which features the catalog offers
    kind: CatalogKind
    #: the features of ``kind`` (computed here, so the frontend need not repeat the table)
    features: list[Feature]
    protect_files: bool
    #: the folder view may split numbered folders
    folder_split: bool
    #: a watched folder named ``hotfolder`` unpacks archives into its numbered siblings
    hotfolder: bool
    #: images per numbered folder (hotfolder, default of "Ordner aufteilen")
    folder_limit: int
    #: days between two scheduled maintenance runs (0: only on demand)
    maintenance_days: int
    #: hour of the day (server time) from which a due run may start
    maintenance_hour: int
    #: end and outcome of the last maintenance run
    maintenance_at: datetime | None
    maintenance_result: dict[str, Any] | None
    #: when the next scheduled run is due (``None``: no schedule or no scheduler)
    maintenance_next: datetime | None
    #: folders (and everything below) the folder view hides in this catalog
    hidden_dirs: list[str]
    #: folders whose images the duplicate scan does not compare with each other
    variant_dirs: list[str]
    default: bool
    active: bool
    created_at: datetime | None


class CatalogsOut(BaseModel):
    """The catalog in use and all catalogs; ``manageable``: they can be changed here."""

    active: CatalogOut
    catalogs: list[CatalogOut]
    manageable: bool


class CatalogCreateIn(BaseModel):
    """A new catalog; optionally with the embeddings of another one, and switched to."""

    name: str = Field(min_length=1, max_length=64)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    kind: CatalogKind = DEFAULT_KIND
    protect_files: bool = False
    folder_split: bool = False
    hotfolder: bool = False
    folder_limit: int = Field(default=2500, ge=1, le=1_000_000)
    #: database of the catalog whose CNN embeddings are copied
    embeddings_from: str | None = None
    #: database of the catalog whose tag tree is copied (without ``tags_exclude``)
    tags_from: str | None = None
    tags_exclude: list[str] = []
    switch: bool = False


class CatalogUpdateIn(BaseModel):
    """Changes of a catalog (``None``: unchanged)."""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    kind: CatalogKind | None = None
    protect_files: bool | None = None
    folder_split: bool | None = None
    hotfolder: bool | None = None
    folder_limit: int | None = Field(default=None, ge=1, le=1_000_000)
    maintenance_days: int | None = Field(default=None, ge=0, le=365)
    maintenance_hour: int | None = Field(default=None, ge=0, le=23)
    #: replaces the list of hidden folders (absolute paths)
    hidden_dirs: list[str] | None = Field(default=None, max_length=1000)
    #: replaces the list of variant folders (absolute paths)
    variant_dirs: list[str] | None = Field(default=None, max_length=1000)


class CatalogPromptsOut(BaseModel):
    """Number of prompts (sidecars read) stored in a catalog."""

    prompts: int


class CatalogSwitchIn(BaseModel):
    """The catalog to switch to (its database)."""

    database: str


class DatabaseInfoOut(BaseModel):
    """The database server and the catalog in use (``/api/about``)."""

    #: PostgreSQL version (``None``: not readable)
    server: str | None
    #: version of the ``vector`` extension in this catalog
    pgvector: str | None
    catalog: str
    database: str
    #: Alembic revision of the catalog's schema
    schema_revision: str | None


class ModelInfoOut(BaseModel):
    """One AI model of the installation (``/api/about``)."""

    key: str
    #: what YAMM uses it for
    purpose: str
    #: model id (Hugging Face id, network or Upscayl model name)
    model: str
    #: the version downloaded (Hugging Face commit, weights file); ``None``: not yet
    revision: str | None
    details: str
    #: whether the optional extra it needs is installed
    installed: bool
    #: that extra (``clip``, ``ml``), ``None`` if none is needed
    extra: str | None


class LibraryOut(BaseModel):
    """An installed library and its version (``None``: not installed)."""

    name: str
    version: str | None


class AboutOut(BaseModel):
    """What the installation consists of (``/api/about``)."""

    version: str
    python: str
    platform: str
    executable: str
    database: DatabaseInfoOut
    models: list[ModelInfoOut]
    libraries: list[LibraryOut]
