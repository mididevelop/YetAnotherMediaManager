"""Pydantic response models of the thumbnail viewer catalog API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from yamm.apps.upscaler.batch import ItemStatus
from yamm.shared.jobs import JobStatus


class UpscaleOut(BaseModel):
    """An existing upscaled version of an image (``url`` serves the file)."""

    id: int
    name: str
    model: str
    scale: int
    url: str


class OriginalOut(BaseModel):
    """The original of an image that points to its upscaled file."""

    path: str
    filename: str
    width: int | None
    height: int | None
    #: how it was upscaled (``None`` if the upscale record is gone)
    model: str | None = None
    scale: int | None = None


class TextFields(BaseModel):
    """Descriptive fields (Darktable's metadata editor); ``""``: cleared in YAMM."""

    title: str | None = None
    description: str | None = None
    creator: str | None = None
    publisher: str | None = None
    rights: str | None = None
    notes: str | None = None


class CameraFields(BaseModel):
    """Camera and exposure; ``exposure_time`` in seconds, ``focal_length`` in mm."""

    camera_maker: str | None = None
    camera_model: str | None = None
    lens: str | None = None
    exposure_time: float | None = None
    aperture: float | None = None
    iso: int | None = None
    focal_length: float | None = None


class SeriesOut(BaseModel):
    """A series of nearly equal images (shown as one stack with its cover)."""

    id: int
    name: str
    #: camera, ai_batch, ai_variation, similar, manual or darktable
    kind: str
    size: int
    cover_id: int | None
    #: place of the image in the series (0 = first; only on an image's series)
    position: int | None = None


class CatalogImageOut(TextFields, CameraFields):
    """An image from the Darktable catalog."""

    id: int
    path: str
    filename: str
    folder: str
    width: int | None
    height: int | None
    taken_at: datetime | None
    #: origin of ``taken_at``: exif, darktable, prompt or file (modification time)
    taken_source: str | None = None
    #: ``image`` or ``video`` (videos show a poster frame and have a ``duration``)
    media_type: str = "image"
    #: length of a video in seconds
    duration: float | None = None
    #: size of a video file in bytes (read from the file system)
    file_size: int | None = None
    rating: int
    rejected: bool
    color_labels: list[int]
    tags: list[str]
    #: subset of ``tags`` assigned in YAMM (these can be removed again)
    user_tags: list[str]
    #: upscaled versions whose files still exist, newest first
    upscales: list[UpscaleOut] = Field(default_factory=list)
    #: set while the image points to its upscaled file (``path``) instead of the original
    original: OriginalOut | None = None
    #: the file was not found by the last check
    missing: bool = False
    #: ``truncated`` (thumbnail with a grey part) or ``unreadable`` (no thumbnail); ``None``: fine
    file_damage: str | None = None
    #: Pillow's message for ``file_damage``
    file_error: str | None = None
    #: path as stored in Darktable (e.g. ``C:\\...``), to remove the image there
    source_path: str = ""
    #: prompt the image was generated with (details via ``/api/prompts/{id}``)
    prompt_id: int | None = None
    #: cosine distance to the source image (only in similarity results)
    distance: float | None = None
    #: the series the image belongs to
    series: SeriesOut | None = None
    #: the same image in other formats of its export set (Tornado ``img/.png``, ``.webp``;
    #: not in the catalog)
    variants: list[str] = Field(default_factory=list)


class ImagePageOut(BaseModel):
    """One page of search results (``total``: ``null`` when not counted)."""

    total: int | None
    offset: int
    images: list[CatalogImageOut]


class CameraCountOut(BaseModel):
    """A camera or lens with the number of catalog images taken with it."""

    name: str
    maker: str | None = None
    images: int


class CamerasOut(BaseModel):
    """Cameras and lenses found in the catalog (for the filter)."""

    cameras: list[CameraCountOut]
    lenses: list[CameraCountOut]


class SimilarPageOut(BaseModel):
    """Catalog images visually similar to ``source``, nearest first."""

    source: CatalogImageOut
    #: false: the source has no stored embedding yet (run a duplicate scan of it)
    indexed: bool
    max_distance: float
    images: list[CatalogImageOut]


class SemanticPageOut(BaseModel):
    """One page of catalog images matching a description or an image, nearest first."""

    #: the search text (empty when searching by ``source``)
    query: str
    #: the image whose content is searched (instead of a text)
    source: CatalogImageOut | None = None
    #: false: ``source`` is not analysed yet (nothing can be found)
    indexed: bool = True
    #: analysed images matching the filter (all of them can be paged through)
    total: int = 0
    offset: int = 0
    images: list[CatalogImageOut]
    #: catalog images analysed for the semantic search (only these can be found)
    analysed: int
    #: an analysis is queued or running (more images become searchable)
    analysing: bool = False


class TagOut(BaseModel):
    """A tag with direct and hierarchical (incl. sub-tags) image counts."""

    id: int
    path: str
    name: str
    depth: int
    parent_id: int | None
    direct: int
    total: int
    user_created: bool
    synonyms: list[str] = Field(default_factory=list)


class FolderOut(BaseModel):
    """A Darktable folder with its image count."""

    folder: str
    images: int


class UnreachableFolderOut(BaseModel):
    """A folder that does not exist although catalog images lie below it."""

    path: str
    images: int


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


class JobOut(BaseModel):
    """A catalog job (Darktable/folder import, XMP export) with progress and result."""

    id: str
    kind: str
    status: JobStatus
    params: dict[str, Any]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    progress: dict[str, Any] | None
    result: dict[str, Any] | None


class TagCreate(BaseModel):
    """A new tag; ``|`` separates hierarchy levels (``Urlaub|2025``)."""

    path: str = Field(min_length=1, max_length=900)


class TagRename(BaseModel):
    """New name for one level of a YAMM tag."""

    name: str = Field(min_length=1, max_length=100)


class TagSynonyms(BaseModel):
    """All synonyms of a tag (replacing the previous ones)."""

    synonyms: list[str] = Field(default_factory=list, max_length=100)


class TagMerge(BaseModel):
    """The tag another one is merged into."""

    into: int


class TaggingRequest(BaseModel):
    """Add tags (by path, created if needed) and/or remove YAMM assignments (by id)."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    add: list[str] = Field(default_factory=list)
    remove: list[int] = Field(default_factory=list)


class ImageTagsOut(BaseModel):
    """Current tags of one image after a tagging request."""

    tags: list[str]
    user_tags: list[str]


class TaggingResultOut(BaseModel):
    """Updated tags of the affected images plus the refreshed tag tree."""

    images: dict[int, ImageTagsOut]
    tags: list[TagOut]


class MetadataPasteRequest(BaseModel):
    """Paste copied metadata onto images; omitted (``null``) parts are not pasted."""

    image_ids: list[int] = Field(min_length=1)
    rating: int | None = Field(None, ge=0, le=5)
    rejected: bool | None = None
    color_labels: list[int] | None = None
    tags: list[str] | None = None
    #: descriptive fields, set to exactly these values
    texts: dict[str, str] | None = None
    #: labels and tags become exactly the copied ones instead of being added
    replace: bool = False


class PastedImageOut(TextFields):
    """Metadata of one image after pasting."""

    rating: int
    rejected: bool
    color_labels: list[int]
    tags: list[str]
    user_tags: list[str]


class PasteResultOut(BaseModel):
    """Updated images plus the refreshed tag tree (pasting may create tags)."""

    images: dict[int, PastedImageOut]
    tags: list[TagOut]


class UpscaleOptionsOut(BaseModel):
    """What the upscaler can do; ``reason`` explains why it is unavailable."""

    available: bool
    reason: str | None
    models: list[str]
    model: str
    scale: int
    scales: list[int]
    output_dir: str
    #: catalog images are written next to their original and then point to the result
    #: (false in a catalog with file protection: results go to ``output_dir``)
    beside_source: bool = False


class UpscaleRequest(BaseModel):
    """Images to upscale: catalog ids and/or files below the media roots."""

    image_ids: list[int] = Field(default_factory=list, max_length=5_000)
    paths: list[str] = Field(default_factory=list, max_length=5_000)
    model: str | None = None
    scale: int | None = None
    overwrite: bool = False


class UpscaleItemOut(BaseModel):
    """One file of an upscale job."""

    input: str
    output: str
    status: ItemStatus
    error: str | None
    seconds: float | None


class UpscaleJobOut(BaseModel):
    """An upscale job with live progress."""

    id: str
    status: JobStatus
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    model: str
    scale: int
    output_dir: str
    total: int
    finished: int
    done: int
    skipped: int
    failed: int
    current: str | None
    items: list[UpscaleItemOut]


class MaintenanceRequest(BaseModel):
    """Options of a maintenance run."""

    thumbnails: bool = True


class MaintenanceJobOut(BaseModel):
    """A maintenance job: file check plus thumbnail pre-generation."""

    id: str
    status: JobStatus
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    thumbnails: bool
    total: int
    checked: int
    missing: int
    newly_missing: int
    found_again: int
    thumbnails_created: int
    thumbnail_errors: int
    truncated: int = 0
    damage_changed: int = 0
    thumbnails_removed: int = 0
    dated: int = 0
    #: PNG/WebP variants of export sets removed from the catalog
    variants_removed: int = 0
    #: prompts whose sidecar was deleted on disk, removed from the database
    prompts_forgotten: int = 0
    seconds: float


class FolderImportRequest(BaseModel):
    """A folder below the media roots to add to the catalog."""

    folder: str
    recursive: bool = True


class WatchFolderIn(BaseModel):
    """A folder below the media roots to watch for new images."""

    folder: str
    recursive: bool = True


class WatchFolderOut(BaseModel):
    """A watched folder and the outcome of its last check."""

    id: int
    path: str
    recursive: bool
    checked_at: datetime | None
    #: new images the last check found (imported right after it)
    found: int
    #: why the last check failed (e.g. folder not reachable)
    error: str | None


class WatchStateOut(BaseModel):
    """Watched folders, minutes between checks (0: on demand only), newest watch import."""

    interval_minutes: int
    folders: list[WatchFolderOut]
    job: JobOut | None
    #: newest hotfolder run (archives unpacked, images sorted, problems)
    hotfolder_job: JobOut | None = None


class FolderCreate(BaseModel):
    """A new folder ``name`` inside ``parent`` (file manager of the folder view)."""

    parent: str
    name: str = Field(min_length=1, max_length=255)


class CreatedFolderOut(BaseModel):
    """A folder created by the file manager."""

    path: str


class ConvertRequest(BaseModel):
    """Catalog images whose PSD files become JPEG files (others are skipped)."""

    image_ids: list[int] = Field(max_length=100_000)
    #: JPEG quality
    quality: int = Field(default=92, ge=50, le=100)
    #: move the PSD files (with their own sidecars) into the trash folder afterwards
    trash: bool = False


class MoveRequest(BaseModel):
    """Move ``sources`` into the folder ``target``, or rename one folder to ``name``."""

    sources: list[str] = Field(max_length=10_000)
    target: str | None = None
    name: str | None = Field(default=None, max_length=255)


class MovePreviewItem(BaseModel):
    """Where one source goes and what the catalog takes along."""

    source: str
    target: str
    #: an image file (moves with its ``sidecars``) rather than a folder
    file: bool
    sidecars: list[str]
    #: catalog images and prompts whose paths move
    images: int
    prompts: int


class MovePreviewOut(BaseModel):
    """The moves a request would make."""

    moves: list[MovePreviewItem]


class SplitRequest(BaseModel):
    """Split the numbered folders (``NN_name``) of ``parent`` at ``limit`` images each."""

    parent: str
    limit: int = Field(default=2500, ge=1, le=1_000_000)
    #: name part of new folders (default: the most common one)
    name: str | None = Field(default=None, max_length=200)
    #: numbered folder left out (new images arrive there)
    hotfolder: str | None = None
    #: delete the folders left without images (if nothing else is in them)
    delete_empty: bool = False


class SplitFolderOut(BaseModel):
    """A numbered folder before and after the split."""

    path: str
    before: int
    after: int
    #: created by the split
    new: bool
    #: other files that stay in it (keep an emptied folder from being deleted)
    others: int


class SplitPreviewOut(BaseModel):
    """What a split would do; nothing changes."""

    name: str
    limit: int
    #: every numbered folder (choices for the hotfolder)
    numbered: list[str]
    folders: list[SplitFolderOut]
    #: image files and groups (an image with its variants and sidecars) moved
    images: int
    groups: int


class CollectionOut(BaseModel):
    """A saved filter."""

    id: int
    name: str
    filter: dict[str, Any]
    updated_at: datetime


class CollectionCreate(BaseModel):
    """Save the UI filter under ``name`` (``overwrite`` replaces one with that name)."""

    name: str
    filter: dict[str, Any]
    overwrite: bool = False


class CollectionUpdate(BaseModel):
    """Rename a collection and/or replace its filter."""

    name: str | None = None
    filter: dict[str, Any] | None = None


class ImageIdsOut(BaseModel):
    """Ids of all images matching a filter."""

    ids: list[int]


class ImageIdsRequest(BaseModel):
    """Catalog images to act on."""

    image_ids: list[int] = Field(min_length=1)


class DeleteRequest(ImageIdsRequest):
    """Images to delete; ``with_originals`` also moves the originals of upscaled ones."""

    with_originals: bool = False


class RestoreResultOut(BaseModel):
    """Images pointing to their original again; upscaled files moved into the trash."""

    restored: int
    moved: dict[str, str]
    #: upscaled path → reason; these images keep their upscaled file
    failed: dict[str, str]


class RemoveResultOut(BaseModel):
    """Images removed from the catalog (files untouched)."""

    removed: int


class DeletePreviewOut(BaseModel):
    """Files deleting some images would move into the trash folder."""

    #: image files (one per path, all Darktable versions)
    images: int
    #: every file to move: images, XMP sidecars and prompt JSON files
    files: list[str]
    #: image paths whose file is already gone (only their sidecars move)
    missing: list[str]
    #: images showing an upscaled file whose original exists (``with_originals`` moves it)
    originals: int = 0


class DeleteResultOut(BaseModel):
    """Images deleted: files moved into ``trash_dir`` with their sidecars."""

    images: int
    #: source → target of every moved file (images, XMP and prompt JSON sidecars)
    moved: dict[str, str]
    #: image path → error; these images stay in the catalog
    failed: dict[str, str]
    #: prompts dropped with their JSON files
    prompts: int
    trash_dir: str


class PromptImportRequest(BaseModel):
    """Read prompt sidecars of one folder (below the media roots) or of the whole catalog."""

    folder: str | None = None
    recursive: bool = True


class FilterIn(BaseModel):
    """The catalog filter of the UI (same meaning as the ``/images`` query parameters)."""

    tags: list[str] = Field(default_factory=list)
    match: Literal["all", "any"] = "all"
    children: bool = True
    #: only images without any tag (together with ``tags`` nothing matches)
    untagged: bool = False
    min_rating: int = Field(0, ge=0, le=5)
    rating_op: Literal["ge", "eq", "le"] = "ge"
    rejected: bool = False
    rejected_only: bool = False
    colors: list[int] = Field(default_factory=list)
    color_match: Literal["any", "all"] = "any"
    filename: str | None = None
    folder: str | None = None
    #: only images in one of these folders (each with its sub-folders if ``recursive``)
    folders: list[str] = Field(default_factory=list, max_length=1000)
    recursive: bool = False
    #: capture date range: ``taken_from`` inclusive, ``taken_to`` exclusive
    taken_from: datetime | None = None
    taken_to: datetime | None = None
    missing: Literal["hide", "show", "only"] = "hide"
    #: only images whose file is truncated or unreadable
    damaged: bool = False
    #: only images or only videos
    media: Literal["image", "video", "pdf"] | None = None
    #: only files with this extension (``mkv``, without the dot)
    extension: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,8}$")
    prompt: str | None = None
    prompt_hash: str | None = None
    has_prompt: bool | None = None
    paths: list[str] = Field(default_factory=list)
    camera: str | None = None
    lens: str | None = None
    #: one image per series (its cover)
    stack: bool = False
    #: only the images of this series
    series_id: int | None = None
    #: only the images of this topic cluster
    cluster_id: int | None = None


class ExportRequest(BaseModel):
    """Images to export: explicit ids (e.g. the selection) or a filter (all matches)."""

    image_ids: list[int] = Field(default_factory=list, max_length=100_000)
    filter: FilterIn | None = None


class ImageEditRequest(TextFields):
    """Metadata changes for several images; omitted (``null``) fields stay unchanged.

    A text field set to ``""`` is cleared.
    """

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    rating: int | None = Field(None, ge=0, le=5)
    rejected: bool | None = None
    add_labels: list[int] = Field(default_factory=list)
    remove_labels: list[int] = Field(default_factory=list)


class ImageMetaOut(TextFields):
    """Editable metadata of one image after an edit."""

    rating: int
    rejected: bool
    color_labels: list[int]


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


class CheckOut(BaseModel):
    """One check of the status page."""

    key: str
    label: str
    #: ``ok``, ``warn``, ``error`` or ``off`` (not configured)
    level: str
    detail: str


class StatusOut(BaseModel):
    """Health of the installation (``/api/status``)."""

    version: str
    catalog: str
    #: the worst level among the checks
    level: str
    checked_at: datetime
    checks: list[CheckOut]


class BackupDirsOut(BaseModel):
    """Sub-folders of ``path`` (folder chooser of the backup target)."""

    path: str
    parent: str | None
    dirs: list[str]


class CatalogOut(BaseModel):
    """A catalog (one database): name, colour, file protection."""

    database: str
    name: str
    color: str | None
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
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    protect_files: bool = False
    folder_split: bool = False
    hotfolder: bool = False
    folder_limit: int = Field(2500, ge=1, le=1_000_000)
    #: database of the catalog whose CNN embeddings are copied
    embeddings_from: str | None = None
    #: database of the catalog whose tag tree is copied (without ``tags_exclude``)
    tags_from: str | None = None
    tags_exclude: list[str] = []
    switch: bool = False


class CatalogUpdateIn(BaseModel):
    """Changes of a catalog (``None``: unchanged)."""

    name: str | None = Field(None, min_length=1, max_length=64)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    protect_files: bool | None = None
    folder_split: bool | None = None
    hotfolder: bool | None = None
    folder_limit: int | None = Field(None, ge=1, le=1_000_000)
    maintenance_days: int | None = Field(None, ge=0, le=365)
    maintenance_hour: int | None = Field(None, ge=0, le=23)


class CatalogSwitchIn(BaseModel):
    """The catalog to switch to (its database)."""

    database: str


class TagPreviewOut(BaseModel):
    """A tag of the source catalog; ``exists``: the target has it already."""

    path: str
    name: str
    depth: int
    images: int
    exists: bool


class TagTransferIn(BaseModel):
    """Tags left out of a transfer (each one alone; the UI adds sub-tags itself)."""

    exclude: list[str] = []


class TagTransferOut(BaseModel):
    """Result of a tag transfer."""

    created: list[str]
    existing: int
    excluded: int


class SeriesCreate(BaseModel):
    """Images that form a new series (they leave their old series)."""

    image_ids: list[int] = Field(min_length=2, max_length=10_000)
    name: str | None = Field(None, max_length=200)


class SeriesFromFolder(BaseModel):
    """A catalog folder whose images become a series (one per sub-folder if recursive)."""

    folder: str = Field(min_length=1, max_length=4096)
    recursive: bool = False


class SeriesChange(BaseModel):
    """New name and/or cover of a series; omitted fields stay."""

    name: str | None = Field(None, min_length=1, max_length=200)
    cover_id: int | None = None


class SeriesAdd(BaseModel):
    """Images and whole series to put into a series (they leave their old series)."""

    image_ids: list[int] = Field(default_factory=list, max_length=10_000)
    #: series absorbed completely; they dissolve
    merge_ids: list[int] = Field(default_factory=list, max_length=1000)
    #: put them before this member (default: at the end)
    before_id: int | None = None


class SeriesMove(BaseModel):
    """Members of a series to move before another member (default: to the end)."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    before_id: int | None = None


class SeriesSplit(BaseModel):
    """The member that starts the new series, and its name."""

    first_id: int
    name: str | None = Field(None, max_length=200)


class SeriesStacks(BaseModel):
    """Images whose whole series are wanted."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)


class SeriesImagesOut(BaseModel):
    """Image ids."""

    image_ids: list[int]


class SeriesLeave(BaseModel):
    """Images to take out of their series."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)


class SeriesDetectRequest(BaseModel):
    """Where and how to look for series (the images of ``filter`` not in a series)."""

    filter: FilterIn = Field(default_factory=FilterIn)
    #: most seconds between two shots of a burst
    camera_gap: float = Field(2.0, gt=0, le=3600)
    #: most seconds between two generated images of a batch or variation
    ai_gap: float = Field(300.0, gt=0, le=86_400)
    #: limit AI series by ``ai_gap``; off: any time apart
    check_ai_gap: bool = True
    #: split bursts where the picture changes (stored embeddings, cosine distance)
    check_look: bool = True
    max_distance: float = Field(0.1, gt=0, le=1)
    #: fewest images of a proposed series
    min_images: int = Field(3, ge=2, le=10_000)


class SeriesProposalIn(BaseModel):
    """A proposed series, in series order."""

    kind: Literal["camera", "ai_batch", "ai_variation", "similar"]
    name: str = Field(min_length=1, max_length=200)
    image_ids: list[int] = Field(min_length=2, max_length=10_000)
    cover_id: int


class SeriesDetectionOut(BaseModel):
    """Series proposed by a detection; nothing is changed yet."""

    #: images looked at (those of the filter that are in no series)
    images: int
    #: all proposals found; ``proposals`` lists at most the first 2000
    total: int
    proposals: list[SeriesProposalIn]


class SeriesApply(BaseModel):
    """Proposals to turn into series."""

    proposals: list[SeriesProposalIn] = Field(min_length=1, max_length=5000)


class SeriesCountOut(BaseModel):
    """How many series or images a change affected."""

    count: int


class SeriesSummaryOut(BaseModel):
    """A series of the overview with its time span."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    first_taken: datetime | None
    last_taken: datetime | None
    #: number of different folders its images lie in
    folders: int
    #: peculiarities: pair, folders, cover, gaps
    issues: list[str] = Field(default_factory=list)


class SeriesListOut(BaseModel):
    """A page of the series overview."""

    #: all series that match the search
    total: int
    items: list[SeriesSummaryOut]


class SeriesMerge(BaseModel):
    """Series to absorb into the target series (name and cover of the target stay)."""

    target_id: int
    series_ids: list[int] = Field(min_length=1, max_length=1000)


class SeriesDissolveMany(BaseModel):
    """Series to dissolve; their images stay."""

    series_ids: list[int] = Field(min_length=1, max_length=1000)


class SeriesIssuesOut(BaseModel):
    """How many series show each peculiarity."""

    pair: int
    folders: int
    cover: int
    gaps: int


class SeriesRepair(BaseModel):
    """Series to repair (renumber, new cover); omitted: all that need it."""

    series_ids: list[int] | None = Field(None, max_length=1000)
