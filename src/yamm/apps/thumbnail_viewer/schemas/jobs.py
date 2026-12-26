"""Background jobs: catalog jobs, upscaling and maintenance runs."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from yamm.apps.upscaler.batch import ItemStatus
from yamm.shared.jobs import JobStatus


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
    #: RAW+JPEG pairs whose JPEG vanished
    companions_dropped: int = 0
    #: images without a lens that got one from their file's EXIF
    lenses_named: int = 0
    #: images whose position was read from their file (once per catalog)
    located: int = 0
    #: videos imported earlier that learnt whether a browser plays them
    videos_checked: int = 0
    #: videos whose dim poster frame was looked for again
    posters_renewed: int = 0
    seconds: float
